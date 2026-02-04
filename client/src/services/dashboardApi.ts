/**
 * Dashboard API Service
 * session-dashboard-server와 통신하는 API 클라이언트
 */

const DASHBOARD_API_URL = 'http://localhost:8090';

export interface SessionSummary {
    running: number;
    stuck: number;
    failed: number;
    completed: number;
    total: number;
}

export interface SessionInfo {
    session_id: string;
    status: string;
    agent: string;
    message?: string;
    updated_at?: string;
    is_stuck: boolean;
    raw_data?: any;
}

export interface SessionListResponse {
    sessions: SessionInfo[];
    total: number;
}

export interface AgentFailureRate {
    agent_name: string;
    total_sessions: number;
    failed_sessions: number;
    failure_rate: number;
}

export interface AgentFailureRatesResponse {
    agents: AgentFailureRate[];
}

export interface RecentError {
    session_id: string;
    agent: string;
    message: string;
    timestamp?: string;
}

export interface RecentErrorsResponse {
    errors: RecentError[];
    total: number;
}

class DashboardApi {
    private baseUrl: string;

    constructor(baseUrl: string = DASHBOARD_API_URL) {
        this.baseUrl = baseUrl;
    }

    private async fetch<T>(endpoint: string): Promise<T> {
        const response = await fetch(`${this.baseUrl}${endpoint}`);
        if (!response.ok) {
            throw new Error(`API Error: ${response.status} ${response.statusText}`);
        }
        return response.json();
    }

    /**
     * 전체 세션 상태 요약 조회
     */
    async getSessionSummary(): Promise<SessionSummary> {
        return this.fetch<SessionSummary>('/api/sessions/summary');
    }

    /**
     * 세션 목록 조회
     */
    async getSessions(
        status?: string,
        agent?: string,
        limit: number = 50
    ): Promise<SessionListResponse> {
        const params = new URLSearchParams();
        if (status) params.append('status', status);
        if (agent) params.append('agent', agent);
        params.append('limit', limit.toString());
        
        const query = params.toString();
        return this.fetch<SessionListResponse>(`/api/sessions?${query}`);
    }

    /**
     * 세션 상세 정보 조회
     */
    async getSessionDetail(sessionId: string): Promise<SessionInfo> {
        return this.fetch<SessionInfo>(`/api/sessions/${sessionId}`);
    }

    /**
     * Agent별 실패율 조회
     */
    async getAgentFailureRates(): Promise<AgentFailureRatesResponse> {
        return this.fetch<AgentFailureRatesResponse>('/api/agents/failure-rates');
    }

    /**
     * 최근 에러 목록 조회
     */
    async getRecentErrors(limit: number = 20): Promise<RecentErrorsResponse> {
        return this.fetch<RecentErrorsResponse>(`/api/errors/recent?limit=${limit}`);
    }

    /**
     * 특정 세션 삭제
     */
    async deleteSession(sessionId: string): Promise<{ success: boolean; deleted_keys: number; error?: string }> {
        const response = await fetch(`${this.baseUrl}/api/sessions/${sessionId}`, {
            method: 'DELETE',
        });
        if (!response.ok) {
            throw new Error(`API Error: ${response.status} ${response.statusText}`);
        }
        return response.json();
    }

    /**
     * 모든 세션 삭제
     */
    async deleteAllSessions(): Promise<{ success: boolean; deleted_keys: number; error?: string }> {
        const response = await fetch(`${this.baseUrl}/api/sessions`, {
            method: 'DELETE',
        });
        if (!response.ok) {
            throw new Error(`API Error: ${response.status} ${response.statusText}`);
        }
        return response.json();
    }
}

export const dashboardApi = new DashboardApi();

