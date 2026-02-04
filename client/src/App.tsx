import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./App.css";
import { a2aClient } from "./services/a2aClient";
import { authService, type UserInfo } from "./services/authService";

interface Message {
    id: string;
    text: string;
    sender: "user" | "bot";
    timestamp: Date;
}

function App() {
    const navigate = useNavigate();
    const [messages, setMessages] = useState<Message[]>([]);
    const [isTyping, setIsTyping] = useState(false);
    const [hasText, setHasText] = useState(false);
    const [connectionError, setConnectionError] = useState<string | null>(null);
    const [isAuthenticated, setIsAuthenticated] = useState(false);
    const [userInfo, setUserInfo] = useState<UserInfo | null>(null);
    const [isCheckingAuth, setIsCheckingAuth] = useState(true);
    const [authError, setAuthError] = useState<string | null>(null);
    const messagesEndRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLInputElement>(null);

    // Unified authentication effect - handles auth_token, errors, and regular auth check
    useEffect(() => {
        const initializeAuth = async () => {
            const params = new URLSearchParams(window.location.search);
            const authToken = params.get("auth_token");
            const error = params.get("error");
            const message = params.get("message");

            // Clear URL parameters first (for all cases)
            if (authToken || error) {
                window.history.replaceState(
                    {},
                    document.title,
                    window.location.pathname
                );
            }

            // Case 1: Handle auth_token from OAuth callback
            if (authToken) {
                try {
                    const success = await authService.exchangeToken(authToken);
                    if (success) {
                        setIsAuthenticated(true);
                        const user = authService.getUserInfo();
                        setUserInfo(user);

                        // Add welcome message
                        const welcomeMessage: Message = {
                            id: `welcome-${Date.now()}`,
                            text: `Hello, ${
                                user?.name || user?.email || "there"
                            }! 👋\n\nWelcome to Netkiller GWS Agent. If you have any questions or need assistance, please feel free to ask!`,
                            sender: "bot",
                            timestamp: new Date(),
                        };
                        setMessages([welcomeMessage]);
                    } else {
                        setAuthError("Failed to complete authentication. Please try again.");
                    }
                } catch (err) {
                    console.error("Token exchange failed:", err);
                    setAuthError("Authentication error. Please try again.");
                }
                setIsCheckingAuth(false);
                return; // Exit early - don't run checkAuth
            }

            // Case 2: Handle error from OAuth callback
            if (error) {
                if (error === "not_super_admin") {
                    setAuthError(
                        "Super Admin access required. Only Google Workspace Super Admins can access this chatbot."
                    );
                } else if (error === "admin_check_failed") {
                    let errorMsg =
                        "An error occurred while verifying admin permissions.";
                    if (message) {
                        if (message.includes("Admin SDK API")) {
                            errorMsg =
                                "Admin SDK API permission required. Please ensure Admin SDK API is enabled in Google Cloud Console.";
                        } else if (
                            message.includes("403") ||
                            message.includes("forbidden")
                        ) {
                            errorMsg =
                                "Insufficient access permissions. Please sign in with a Super Admin account.";
                        } else if (
                            message.includes("401") ||
                            message.includes("unauthorized")
                        ) {
                            errorMsg =
                                "Authentication required. Please sign in again.";
                        } else {
                            errorMsg = `Admin verification failed: ${message
                                .split(":")[0]
                                .substring(0, 100)}`;
                        }
                    }
                    setAuthError(errorMsg);
                } else {
                    setAuthError(message || "An error occurred during login.");
                }
                setIsCheckingAuth(false);
                return; // Exit early
            }

            // Case 3: Regular auth check (localStorage or session)
            try {
                const authenticated = await authService.checkAuth();
                setIsAuthenticated(authenticated);
                if (authenticated) {
                    const user = authService.getUserInfo();
                    setUserInfo(user);

                    // Add welcome message when user first logs in
                    if (messages.length === 0) {
                        const welcomeMessage: Message = {
                            id: `welcome-${Date.now()}`,
                            text: `Hello, ${
                                user?.name || user?.email || "there"
                            }! 👋\n\nWelcome to Netkiller GWS Agent. If you have any questions or need assistance, please feel free to ask!`,
                            sender: "bot",
                            timestamp: new Date(),
                        };
                        setMessages([welcomeMessage]);
                    }
                }
            } catch (err) {
                console.error("Failed to check auth status:", err);
                setIsAuthenticated(false);
            } finally {
                setIsCheckingAuth(false);
            }
        };

        initializeAuth();
    }, []);

    const scrollToBottom = () => {
        messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    };

    useEffect(() => {
        scrollToBottom();
    }, [messages, isTyping]);

    const handleSendMessage = async () => {
        const currentText = inputRef.current?.value || "";

        if (!currentText.trim() || isTyping) return;

        const userMessage: Message = {
            id: Date.now().toString(),
            text: currentText,
            sender: "user",
            timestamp: new Date(),
        };

        setMessages((prev) => [...prev, userMessage]);

        if (inputRef.current) {
            inputRef.current.value = "";
        }
        setHasText(false);

        setIsTyping(true);
        setConnectionError(null);

        try {
            // Use workflow streaming for real-time step updates
            for await (const event of a2aClient.sendWorkflowStream(currentText)) {
                // Handle each event type
                switch (event.type) {
                    case "planning":
                    case "plan_ready":
                    case "step_start":
                        // Show status messages
                        const statusMessage: Message = {
                            id: `status-${Date.now()}-${Math.random()}`,
                            text: event.message || "",
                            sender: "bot",
                            timestamp: new Date(),
                        };
                        setMessages((prev) => [...prev, statusMessage]);
                        break;

                    case "step_complete":
                        // ⭐ Show formatted result immediately
                        if (event.user_message) {
                            const stepMessage: Message = {
                                id: `step-${event.agent}-${Date.now()}`,
                                text: event.user_message,
                                sender: "bot",
                                timestamp: new Date(),
                            };
                            setMessages((prev) => [...prev, stepMessage]);
                        }
                        break;

                    case "system_notice":
                        // Show system notice (e.g., Redis fallback warning)
                        const noticeMessage: Message = {
                            id: `notice-${Date.now()}`,
                            text: event.message || "시스템 알림",
                            sender: "bot",
                            timestamp: new Date(),
                        };
                        setMessages((prev) => [...prev, noticeMessage]);
                        break;

                    case "step_stopped":
                    case "step_error":
                    case "need_info":
                    case "error":
                        // Show error/warning messages with proper formatting
                        // Check code first (from server), then status, then type
                        const errorStatus = event.code || event.status || event.type;
                        const agentName = event.agent || "에이전트";
                        let errorIcon = "⚠️";
                        let defaultMessage = "오류가 발생했습니다.";
                        
                        // Customize icon and message based on error code/status
                        if (errorStatus === "AGENT_UNREACHABLE") {
                            errorIcon = "🔌";
                            defaultMessage = `${agentName}와 연결되지 않았습니다. 서비스가 실행 중인지 확인해주세요.`;
                        } else if (errorStatus === "AGENT_TIMEOUT") {
                            errorIcon = "⏱️";
                            defaultMessage = `${agentName} 응답 대기 시간이 초과되었습니다.`;
                        } else if (errorStatus === "need_info") {
                            errorIcon = "❓";
                            defaultMessage = "추가 정보가 필요합니다.";
                        } else if (errorStatus === "no_data") {
                            errorIcon = "📭";
                            defaultMessage = "검색 결과가 없습니다.";
                        } else if (errorStatus === "error" || errorStatus === "fail") {
                            errorIcon = "❌";
                            defaultMessage = "작업 중 오류가 발생했습니다.";
                        }
                        
                        // Use server message if available, otherwise use default
                        const errorText = event.message || event.user_message || defaultMessage;
                        
                        const errorMessage: Message = {
                            id: `error-${Date.now()}`,
                            text: `${errorIcon} ${errorText}`,
                            sender: "bot",
                            timestamp: new Date(),
                        };
                        setMessages((prev) => [...prev, errorMessage]);
                        break;

                    case "workflow_complete":
                        // Show completion message
                        const completeMessage: Message = {
                            id: `complete-${Date.now()}`,
                            text: event.message || "🎉 작업이 완료되었습니다.",
                            sender: "bot",
                            timestamp: new Date(),
                        };
                        setMessages((prev) => [...prev, completeMessage]);
                        break;

                    case "need_confirmation":
                        // ⭐ Show confirmation request message
                        const confirmMessage: Message = {
                            id: `confirm-${Date.now()}`,
                            text: event.message || "확인이 필요합니다.",
                            sender: "bot",
                            timestamp: new Date(),
                        };
                        setMessages((prev) => [...prev, confirmMessage]);
                        break;
                }

            }
        } catch (error) {
            console.error("Workflow Error:", error);

            const errorMessage: Message = {
                id: `error-${Date.now()}`,
                text: "Sorry, I'm having trouble connecting to the agent. Please check if the server is running.",
                sender: "bot",
                timestamp: new Date(),
            };
            setMessages((prev) => [...prev, errorMessage]);

            setConnectionError(
                error instanceof Error ? error.message : "Connection failed"
            );
        } finally {
            setIsTyping(false);
        }
    };

    const handleKeyPress = (e: React.KeyboardEvent<HTMLInputElement>) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            handleSendMessage();
        }
    };

    const handleInputChange = () => {
        const text = inputRef.current?.value || "";
        const hasContent = text.trim().length > 0;
        if (hasContent !== hasText) {
            setHasText(hasContent);
        }
    };

    const handleLogin = () => {
        authService.login();
    };

    const handleLogout = async () => {
        await authService.signOut();
        setIsAuthenticated(false);
        setUserInfo(null);
        setMessages([]);
    };

    // Show loading state while checking auth
    if (isCheckingAuth) {
        return (
            <div className="app-container">
                <div className="chatbot-wrapper">
                    <div className="chatbot-header">
                        <h1 className="chatbot-title">Netkiller GWS Agent</h1>
                        <p className="chatbot-subtitle">Loading...</p>
                    </div>
                </div>
            </div>
        );
    }

    // Show login prompt if not authenticated
    if (!isAuthenticated) {
        return (
            <div className="app-container">
                <div className="chatbot-wrapper">
                    <div className="chatbot-header">
                        <h1 className="chatbot-title">Netkiller GWS Agent</h1>
                        <p className="chatbot-subtitle">
                            Please sign in to continue
                        </p>
                    </div>
                    <div className="messages-container">
                        <div className="empty-state">
                            {!authError && (
                                <>
                                    <div className="empty-state-icon">🔐</div>
                                    <h2 className="empty-state-title">
                                        Authentication Required
                                    </h2>
                                    <p className="empty-state-subtitle">
                                        Sign in with your Google Workspace
                                        account to access the chatbot.
                                        <br />
                                        <strong>Note:</strong> Only Super Admins
                                        can access this chatbot.
                                    </p>
                                </>
                            )}
                            {authError && (
                                <div
                                    style={{
                                        marginTop: "24px",
                                        padding: "20px 24px",
                                        background:
                                            "linear-gradient(135deg, #fff5f5 0%, #ffe5e5 100%)",
                                        border: "2px solid #ff6b6b",
                                        borderRadius: "12px",
                                        color: "#c92a2a",
                                        fontSize: "15px",
                                        maxWidth: "520px",
                                        margin: "24px auto",
                                        textAlign: "left",
                                        boxShadow:
                                            "0 4px 12px rgba(255, 107, 107, 0.15)",
                                        lineHeight: "1.6",
                                        position: "relative",
                                    }}
                                >
                                    {/* Close button */}
                                    <button
                                        onClick={() => setAuthError(null)}
                                        style={{
                                            position: "absolute",
                                            top: "12px",
                                            right: "12px",
                                            background: "transparent",
                                            border: "none",
                                            fontSize: "20px",
                                            cursor: "pointer",
                                            color: "#c92a2a",
                                            padding: "4px 8px",
                                            borderRadius: "4px",
                                            transition: "background-color 0.2s",
                                        }}
                                        onMouseEnter={(e) => {
                                            e.currentTarget.style.backgroundColor =
                                                "rgba(0, 0, 0, 0.1)";
                                        }}
                                        onMouseLeave={(e) => {
                                            e.currentTarget.style.backgroundColor =
                                                "transparent";
                                        }}
                                        title="Close"
                                    >
                                        ×
                                    </button>

                                    <div
                                        style={{
                                            display: "flex",
                                            alignItems: "flex-start",
                                            gap: "12px",
                                        }}
                                    >
                                        <span
                                            style={{
                                                fontSize: "24px",
                                                flexShrink: 0,
                                            }}
                                        >
                                            ⚠️
                                        </span>
                                        <div
                                            style={{
                                                flex: 1,
                                                paddingRight: "24px",
                                            }}
                                        >
                                            <div
                                                style={{
                                                    fontWeight: "600",
                                                    marginBottom: "8px",
                                                    fontSize: "16px",
                                                    color: "#c92a2a",
                                                }}
                                            >
                                                Login Failed
                                            </div>
                                            <div
                                                style={{
                                                    fontSize: "14px",
                                                    color: "#862e2e",
                                                    wordBreak: "break-word",
                                                }}
                                            >
                                                {authError}
                                            </div>
                                            {authError.includes(
                                                "Admin SDK API"
                                            ) && (
                                                <div
                                                    style={{
                                                        marginTop: "12px",
                                                        padding: "12px",
                                                        backgroundColor:
                                                            "rgba(255, 255, 255, 0.7)",
                                                        borderRadius: "6px",
                                                        fontSize: "13px",
                                                        color: "#5c5c5c",
                                                    }}
                                                >
                                                    💡 <strong>Tip:</strong> You
                                                    need to sign in with a
                                                    Google Workspace Super Admin
                                                    account.
                                                </div>
                                            )}

                                            {/* Action button */}
                                            <button
                                                onClick={() =>
                                                    setAuthError(null)
                                                }
                                                style={{
                                                    marginTop: "16px",
                                                    padding: "10px 20px",
                                                    fontSize: "14px",
                                                    backgroundColor: "#c92a2a",
                                                    color: "white",
                                                    border: "none",
                                                    borderRadius: "6px",
                                                    cursor: "pointer",
                                                    fontWeight: "500",
                                                    transition:
                                                        "background-color 0.2s",
                                                    width: "100%",
                                                }}
                                                onMouseEnter={(e) => {
                                                    e.currentTarget.style.backgroundColor =
                                                        "#a61e1e";
                                                }}
                                                onMouseLeave={(e) => {
                                                    e.currentTarget.style.backgroundColor =
                                                        "#c92a2a";
                                                }}
                                            >
                                                OK, Try Again
                                            </button>
                                        </div>
                                    </div>
                                </div>
                            )}
                            {!authError && (
                                <button
                                    onClick={handleLogin}
                                    style={{
                                        marginTop: "20px",
                                        padding: "12px 24px",
                                        fontSize: "16px",
                                        backgroundColor: "#4285f4",
                                        color: "white",
                                        border: "none",
                                        borderRadius: "8px",
                                        cursor: "pointer",
                                        fontWeight: "500",
                                    }}
                                >
                                    Sign in with Google
                                </button>
                            )}
                        </div>
                    </div>
                </div>
            </div>
        );
    }

    return (
        <div className="app-container">
            <div className="chatbot-wrapper">
                <div className="chatbot-header">
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            width: "100%",
                        }}
                    >
                        <div>
                            <h1 className="chatbot-title">
                                Netkiller GWS Agent
                            </h1>
                            <p className="chatbot-subtitle">
                                {connectionError ? (
                                    <span style={{ color: "#ff6b6b" }}>
                                        ⚠️ {connectionError}
                                    </span>
                                ) : (
                                    `Welcome, ${
                                        userInfo?.name ||
                                        userInfo?.email ||
                                        "User"
                                    }!`
                                )}
                            </p>
                        </div>
                        <div
                            style={{
                                display: "flex",
                                alignItems: "center",
                                gap: "12px",
                                position: "relative",
                                zIndex: 1,
                            }}
                        >
                            {userInfo?.picture && (
                                <img
                                    src={userInfo.picture}
                                    alt={userInfo.name || userInfo.email}
                                    style={{
                                        width: "40px",
                                        height: "40px",
                                        borderRadius: "50%",
                                        objectFit: "cover",
                                        border: "2px solid #f0f0f0",
                                        boxShadow:
                                            "0 2px 4px rgba(0, 0, 0, 0.1)",
                                    }}
                                />
                            )}
                            <button
                                onClick={() => {
                                    console.log("dashboard");
                                    navigate('/dashboard')
                                }}
                                onMouseEnter={(e) => {
                                    e.currentTarget.style.background =
                                        "linear-gradient(135deg, #667eea 0%, #764ba2 100%)";
                                    e.currentTarget.style.color = "#fff";
                                    e.currentTarget.style.transform =
                                        "translateY(-2px)";
                                    e.currentTarget.style.boxShadow =
                                        "0 6px 20px rgba(102, 126, 234, 0.4)";
                                }}
                                onMouseLeave={(e) => {
                                    e.currentTarget.style.background =
                                        "linear-gradient(135deg, #e8f5e9 0%, #c8e6c9 100%)";
                                    e.currentTarget.style.color = "#2e7d32";
                                    e.currentTarget.style.transform =
                                        "translateY(0)";
                                    e.currentTarget.style.boxShadow =
                                        "0 2px 8px rgba(0, 0, 0, 0.1)";
                                }}
                                style={{
                                    padding: "10px 20px",
                                    fontSize: "14px",
                                    background:
                                        "linear-gradient(135deg, #e8f5e9 0%, #c8e6c9 100%)",
                                    color: "#2e7d32",
                                    border: "none",
                                    borderRadius: "8px",
                                    cursor: "pointer",
                                    fontWeight: "600",
                                    transition:
                                        "all 0.3s cubic-bezier(0.4, 0, 0.2, 1)",
                                    boxShadow: "0 2px 8px rgba(0, 0, 0, 0.1)",
                                }}
                            >
                                📊 Dashboard
                            </button>
                            <button
                                onClick={() => navigate('/policy-dashboard')}
                                onMouseEnter={(e) => {
                                    e.currentTarget.style.background =
                                        "linear-gradient(135deg, #667eea 0%, #764ba2 100%)";
                                    e.currentTarget.style.color = "#fff";
                                    e.currentTarget.style.transform =
                                        "translateY(-2px)";
                                    e.currentTarget.style.boxShadow =
                                        "0 6px 20px rgba(102, 126, 234, 0.4)";
                                }}
                                onMouseLeave={(e) => {
                                    e.currentTarget.style.background =
                                        "linear-gradient(135deg, #fff3e0 0%, #ffe0b2 100%)";
                                    e.currentTarget.style.color = "#e65100";
                                    e.currentTarget.style.transform =
                                        "translateY(0)";
                                    e.currentTarget.style.boxShadow =
                                        "0 2px 8px rgba(0, 0, 0, 0.1)";
                                }}
                                style={{
                                    padding: "10px 20px",
                                    fontSize: "14px",
                                    background:
                                        "linear-gradient(135deg, #fff3e0 0%, #ffe0b2 100%)",
                                    color: "#e65100",
                                    border: "none",
                                    borderRadius: "8px",
                                    cursor: "pointer",
                                    fontWeight: "600",
                                    transition:
                                        "all 0.3s cubic-bezier(0.4, 0, 0.2, 1)",
                                    boxShadow: "0 2px 8px rgba(0, 0, 0, 0.1)",
                                }}
                            >
                                ⚙️ Policy
                            </button>
                            <button
                                onClick={handleLogout}
                                onMouseEnter={(e) => {
                                    e.currentTarget.style.background =
                                        "linear-gradient(135deg, #667eea 0%, #764ba2 100%)";
                                    e.currentTarget.style.color = "#fff";
                                    e.currentTarget.style.transform =
                                        "translateY(-2px)";
                                    e.currentTarget.style.boxShadow =
                                        "0 6px 20px rgba(102, 126, 234, 0.4)";
                                }}
                                onMouseLeave={(e) => {
                                    e.currentTarget.style.background =
                                        "linear-gradient(135deg, #f5f7fa 0%, #c3cfe2 100%)";
                                    e.currentTarget.style.color = "#4a5568";
                                    e.currentTarget.style.transform =
                                        "translateY(0)";
                                    e.currentTarget.style.boxShadow =
                                        "0 2px 8px rgba(0, 0, 0, 0.1)";
                                }}
                                style={{
                                    padding: "10px 20px",
                                    fontSize: "14px",
                                    background:
                                        "linear-gradient(135deg, #f5f7fa 0%, #c3cfe2 100%)",
                                    color: "#4a5568",
                                    border: "none",
                                    borderRadius: "8px",
                                    cursor: "pointer",
                                    fontWeight: "600",
                                    transition:
                                        "all 0.3s cubic-bezier(0.4, 0, 0.2, 1)",
                                    boxShadow: "0 2px 8px rgba(0, 0, 0, 0.1)",
                                }}
                            >
                                Sign Out
                            </button>
                        </div>
                    </div>
                </div>

                <div className="messages-container">
                    {messages.length === 0 ? (
                        <div className="empty-state">
                            <div className="empty-state-icon">💬</div>
                            <h2 className="empty-state-title">
                                Start a conversation
                            </h2>
                            <p className="empty-state-subtitle">
                                Hello! Feel free to ask anything you're curious
                                about.
                            </p>
                        </div>
                    ) : (
                        <>
                            {messages.map((message) => {
                                if (message.sender === "bot" && !message.text) {
                                    return null;
                                }

                                return (
                                    <div
                                        key={message.id}
                                        className={`message ${message.sender}`}
                                    >
                                        <div className="message-avatar">
                                            {message.sender === "user" ? (
                                                userInfo?.picture ? (
                                                    <img
                                                        src={userInfo.picture}
                                                        alt={
                                                            userInfo.name ||
                                                            userInfo.email
                                                        }
                                                        style={{
                                                            width: "100%",
                                                            height: "100%",
                                                            borderRadius: "50%",
                                                            objectFit: "cover",
                                                        }}
                                                    />
                                                ) : (
                                                    "👤"
                                                )
                                            ) : (
                                                "🤖"
                                            )}
                                        </div>
                                        <div className="message-content">
                                            <ReactMarkdown
                                                remarkPlugins={[remarkGfm]}
                                                components={{
                                                    a: ({ node, ...props }) => (
                                                        <a
                                                            {...props}
                                                            target="_blank"
                                                            rel="noopener noreferrer"
                                                        />
                                                    ),
                                                }}
                                            >
                                                {message.text}
                                            </ReactMarkdown>
                                        </div>
                                    </div>
                                );
                            })}
                            {isTyping && (
                                <div className="message bot">
                                    <div className="message-avatar">🤖</div>
                                    <div className="message-content">
                                        <div className="typing-indicator">
                                            <span className="typing-dot"></span>
                                            <span className="typing-dot"></span>
                                            <span className="typing-dot"></span>
                                        </div>
                                    </div>
                                </div>
                            )}
                            <div ref={messagesEndRef} />
                        </>
                    )}
                </div>

                <div className="input-container">
                    <div className="input-wrapper">
                        <input
                            ref={inputRef}
                            type="text"
                            className="message-input"
                            placeholder="Type your message..."
                            onChange={handleInputChange}
                            onKeyPress={handleKeyPress}
                            disabled={isTyping}
                        />
                        <button
                            className="send-button"
                            onClick={handleSendMessage}
                            disabled={!hasText || isTyping}
                            aria-label="Send message"
                        >
                            ➤
                        </button>
                    </div>
                </div>
            </div>
        </div>
    );
}

export default App;
