/**
 * A2A (Agent-to-Agent) Protocol Client
 * Client for communicating with A2A-compatible agents using JSON-RPC 2.0
 */

import type { A2ARequest, A2AResponse, A2AResult } from "./a2aTypes";

/**
 * Configuration for A2A client
 */
export interface A2AClientConfig {
    baseUrl: string;
    userId?: string;
}

/**
 * Chunk object yielded to the UI during streaming
 */
export interface A2AStreamChunk {
    text?: string;
    isFunctionCall?: boolean;
    functionName?: string;
    agentName?: string;
    isFunctionResponse?: boolean;
    isDone?: boolean;
}

/**
 * Workflow streaming event types
 */
export interface WorkflowStreamEvent {
    type:
        | "planning"
        | "plan_ready"
        | "step_start"
        | "step_complete"
        | "step_stopped"
        | "step_error"
        | "workflow_complete"
        | "need_info"
        | "need_confirmation"
        | "system_notice"
        | "error";
    message?: string;
    step_index?: number;
    agent?: string;
    user_message?: string;
    output?: Record<string, unknown>;
    steps?: string[];
    results?: Array<Record<string, unknown>>;
    status?: string;
    code?: string;  // Error code (e.g., AGENT_UNREACHABLE, AGENT_TIMEOUT)
}

// ----------------------------------------------------------------------
// Internal Types for ADK Stream Events
// These types map the raw JSON-RPC 'result' structure used by Google ADK
// ----------------------------------------------------------------------
interface AdkStreamResult extends A2AResult {
    kind?: "artifact-update" | "status-update";
    artifact?: {
        role: string;
        parts?: Array<{ kind: string; text?: string }>;
    };
    status?: {
        message?: {
            role: string;
            parts?: Array<{
                kind: string;
                text?: string;
                data?: any;
                metadata?: { adk_type?: string };
            }>;
        };
    };
}

/**
 * A2A Client for agent communication
 */
export class A2AClient {
    private baseUrl: string;
    private sessionId: string;
    private userId: string;

    constructor(config: A2AClientConfig) {
        this.baseUrl = config.baseUrl;

        // Try to recover session ID from localStorage
        const savedSessionId = localStorage.getItem("a2a_session_id");
        if (savedSessionId) {
            this.sessionId = savedSessionId;
            console.log(`🔄 Restored session ID: ${this.sessionId}`);
        } else {
            this.sessionId = this.generateId();
            localStorage.setItem("a2a_session_id", this.sessionId);
            console.log(`✨ Created new session ID: ${this.sessionId}`);
        }

        this.userId = config.userId || `user-${Date.now()}`;
    }

    /**
     * Generate unique ID for requests and sessions
     */
    private generateId(): string {
        return `${Date.now()}-${Math.random().toString(36).substring(2, 9)}`;
    }

    /**
     * Send a message to the agent and get complete response (Non-streaming)
     */
    async sendMessage(text: string): Promise<string> {
        const request: A2ARequest = {
            jsonrpc: "2.0",
            method: "message/send",
            params: {
                message: {
                    messageId: this.generateId(),
                    role: "user",
                    parts: [{ text }],
                },
                context: {
                    session_id: this.sessionId, // ★ 핵심: 서버에서 읽는 필드
                },
                user_id: this.userId,
                stream: false,
            },
            id: this.generateId(),
        };

        try {
            const response = await fetch(`${this.baseUrl}/a2a/app`, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                },
                credentials: "include", // Include session cookie if needed
                body: JSON.stringify(request),
            });

            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }

            const data: A2AResponse = await response.json();

            if (data.error) {
                throw new Error(
                    `A2A Error (${data.error.code}): ${data.error.message}`
                );
            }

            // Extract text from response message parts
            const responseText = data.result?.message?.parts
                .map((part) => part.text)
                .join("");

            return responseText || "";
        } catch (error) {
            if (error instanceof Error) {
                throw new Error(`Failed to send message: ${error.message}`);
            }
            throw new Error("Failed to send message: Unknown error");
        }
    }

    /**
     * Send a message with streaming response support
     */
    async *sendMessageStream(
        text: string
    ): AsyncGenerator<A2AStreamChunk, void, unknown> {
        // 🚨 CRITICAL FIX: Ensure session_id is included in params
        const parts = [{ text }, { text: `__session_id:${this.sessionId}` }];

        const request: A2ARequest = {
            jsonrpc: "2.0",
            method: "message/stream",
            params: {
                message: {
                    messageId: this.generateId(),
                    role: "user",
                    parts,
                },
                stream: true,
            },
            id: this.generateId(),
        };

        // console.log(`[A2A Client] Request Payload:`, JSON.stringify(request, null, 2));

        try {
            const response = await fetch(`${this.baseUrl}/a2a/app`, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    Accept: "text/event-stream",
                },
                credentials: "include",
                body: JSON.stringify(request),
            });

            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }

            const reader = response.body?.getReader();
            if (!reader) throw new Error("Response body is not readable");

            const decoder = new TextDecoder();
            let buffer = "";
            let lastYieldedText = ""; // Deduplication buffer

            while (true) {
                const { done, value } = await reader.read();
                if (done) break;

                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split("\n");
                // Keep the last partial line in the buffer
                buffer = lines.pop() || "";

                for (const line of lines) {
                    // ADK sends SSE format: "data: {...json...}"
                    if (line.startsWith("data: ")) {
                        const dataStr = line.slice(6).trim();
                        if (dataStr === "[DONE]") {
                            yield { isDone: true };
                            return;
                        }

                        try {
                            const parsed = JSON.parse(dataStr);

                            // Handle JSON-RPC Errors
                            if (parsed.error) {
                                throw new Error(
                                    `A2A Error: ${parsed.error.message}`
                                );
                            }

                            if (parsed.jsonrpc === "2.0" && parsed.result) {
                                // Cast to internal type to handle 'kind' and 'status' fields
                                const result = parsed.result as AdkStreamResult;

                                const chunkToYield: A2AStreamChunk = {};
                                let hasUpdate = false;

                                // ---------------------------------------------------------
                                // 1. Artifact Update (Usually partial text generation)
                                // ---------------------------------------------------------
                                if (
                                    result.kind === "artifact-update" &&
                                    result.artifact
                                ) {
                                    if (result.artifact.role === "user")
                                        continue;

                                    if (result.artifact.parts) {
                                        for (const part of result.artifact
                                            .parts) {
                                            if (
                                                part.kind === "text" &&
                                                part.text
                                            ) {
                                                chunkToYield.text = part.text;
                                            }
                                        }
                                    }
                                }

                                // ---------------------------------------------------------
                                // 2. Status Update (Text + Function Calls)
                                // ---------------------------------------------------------
                                else if (
                                    result.kind === "status-update" &&
                                    result.status?.message
                                ) {
                                    const msg = result.status.message;
                                    if (msg.role === "user") continue;

                                    if (msg.parts) {
                                        for (const part of msg.parts) {
                                            // A. Handle text parts (Finalized text)
                                            if (
                                                part.kind === "text" &&
                                                part.text
                                            ) {
                                                chunkToYield.text = part.text;
                                            }

                                            // B. Handle Function Calls
                                            else if (
                                                part.kind === "data" &&
                                                part.metadata?.adk_type ===
                                                    "function_call"
                                            ) {
                                                chunkToYield.isFunctionCall =
                                                    true;
                                                chunkToYield.functionName =
                                                    part.data?.name;
                                                // Extract agent_name if available (e.g. for sub-agent routing)
                                                chunkToYield.agentName =
                                                    part.data?.args?.agent_name;
                                                hasUpdate = true;
                                            }

                                            // C. Handle Function Responses (Completion signals)
                                            else if (
                                                part.kind === "data" &&
                                                part.metadata?.adk_type ===
                                                    "function_response"
                                            ) {
                                                chunkToYield.isFunctionResponse =
                                                    true;
                                                hasUpdate = true;
                                            }
                                        }
                                    }
                                }

                                // ---------------------------------------------------------
                                // 3. Deduplication and Yield Logic
                                // ---------------------------------------------------------
                                // Only update text if it's different from what we last sent
                                // (ADK sometimes sends the full accumulated text)
                                if (chunkToYield.text) {
                                    if (chunkToYield.text !== lastYieldedText) {
                                        lastYieldedText = chunkToYield.text;
                                        hasUpdate = true;
                                    } else {
                                        // It's a duplicate text chunk, ignore text field
                                        delete chunkToYield.text;
                                    }
                                }

                                if (hasUpdate) {
                                    yield chunkToYield;
                                }
                            }
                        } catch (parseError) {
                            console.warn(
                                "Failed to parse streaming chunk:",
                                parseError,
                                line
                            );
                        }
                    }
                }
            }
        } catch (error) {
            if (error instanceof Error) {
                throw new Error(`Streaming failed: ${error.message}`);
            }
            throw new Error("Streaming failed: Unknown error");
        }
    }

    /**
     * Get current session ID
     */
    getSessionId(): string {
        return this.sessionId;
    }

    /**
     * Send workflow request with real-time streaming updates.
     * Each step result is yielded immediately upon completion.
     */
    async *sendWorkflowStream(
        query: string
    ): AsyncGenerator<WorkflowStreamEvent, void, unknown> {
        const requestBody = {
            session_id: this.sessionId,
            query: query,
        };

        console.log(`📡 [Workflow Stream] Starting for session: ${this.sessionId}`);

        try {
            const response = await fetch(`${this.baseUrl}/api/workflow/stream`, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    Accept: "text/event-stream",
                },
                credentials: "include",
                body: JSON.stringify(requestBody),
            });

            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }

            const reader = response.body?.getReader();
            if (!reader) throw new Error("Response body is not readable");

            const decoder = new TextDecoder();
            let buffer = "";

            while (true) {
                const { done, value } = await reader.read();
                if (done) break;

                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split("\n");
                buffer = lines.pop() || "";

                for (const line of lines) {
                    if (line.startsWith("data: ")) {
                        const dataStr = line.slice(6).trim();

                        if (dataStr === "[DONE]") {
                            console.log("✅ [Workflow Stream] Complete");
                            return;
                        }

                        try {
                            const event = JSON.parse(dataStr) as WorkflowStreamEvent;
                            console.log(`📨 [Workflow Event] ${event.type}:`, event.message || event.agent);
                            yield event;
                        } catch (parseError) {
                            console.warn("Failed to parse workflow event:", parseError);
                        }
                    }
                }
            }
        } catch (error) {
            if (error instanceof Error) {
                throw new Error(`Workflow streaming failed: ${error.message}`);
            }
            throw new Error("Workflow streaming failed: Unknown error");
        }
    }

    /**
     * Reset session (creates new session ID)
     */
    resetSession(): void {
        this.sessionId = this.generateId();
        localStorage.setItem("a2a_session_id", this.sessionId);
        console.log(`🔄 Reset session ID: ${this.sessionId}`);
    }
}

// Create singleton instance with environment variable
const agentUrl = import.meta.env.VITE_AGENT_URL;

export const a2aClient = new A2AClient({
    baseUrl: agentUrl,
});

export default A2AClient;
