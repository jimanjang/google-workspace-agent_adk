/**
 * Policy API Service
 * policy-dashboard-server와 통신하는 API 클라이언트
 */

const POLICY_API_URL = 'http://localhost:8091';

// ========================================
// Types
// ========================================

export interface UrlBlockSettings {
    blocked_urls: string[];
    allowed_urls: string[];
    org_unit_id?: string;
}

export interface UrlBlockResponse {
    success: boolean;
    data?: UrlBlockSettings;
    message?: string;
    error?: string;
}

export interface TwoFactorSettings {
    enabled: boolean;
    org_unit_path?: string;
}

export interface TwoFactorResponse {
    success: boolean;
    data?: TwoFactorSettings;
    message?: string;
    error?: string;
}

export interface User2FAStatus {
    email: string;
    name: string;
    is_enrolled_in_2sv: boolean;
    is_enforced_in_2sv: boolean;
}

export interface Users2FAResponse {
    success: boolean;
    data?: User2FAStatus[];
    total?: number;
    error?: string;
}

// ========================================
// API Client
// ========================================

class PolicyApi {
    private baseUrl: string;

    constructor(baseUrl: string = POLICY_API_URL) {
        this.baseUrl = baseUrl;
    }

    private async fetch<T>(endpoint: string, options?: RequestInit): Promise<T> {
        const response = await fetch(`${this.baseUrl}${endpoint}`, {
            ...options,
            headers: {
                'Content-Type': 'application/json',
                ...options?.headers,
            },
        });
        if (!response.ok) {
            throw new Error(`API Error: ${response.status} ${response.statusText}`);
        }
        return response.json();
    }

    // ========================================
    // Chrome Policy - URL Block
    // ========================================

    /**
     * URL 차단/허용 설정 조회
     */
    async getUrlBlockSettings(): Promise<UrlBlockResponse> {
        return this.fetch<UrlBlockResponse>('/api/policy/chrome/url-block');
    }

    /**
     * URL 차단/허용 설정 업데이트
     */
    async updateUrlBlockSettings(data: {
        blocked_urls?: string[];
        allowed_urls?: string[];
    }): Promise<UrlBlockResponse> {
        return this.fetch<UrlBlockResponse>('/api/policy/chrome/url-block', {
            method: 'PATCH',
            body: JSON.stringify(data),
        });
    }

    // ========================================
    // Cloud Identity - 2FA
    // ========================================

    /**
     * 2FA 설정 조회
     */
    async get2FASettings(): Promise<TwoFactorResponse> {
        return this.fetch<TwoFactorResponse>('/api/policy/identity/2fa');
    }

    /**
     * 2FA 토글
     */
    async toggle2FA(enabled: boolean): Promise<TwoFactorResponse> {
        return this.fetch<TwoFactorResponse>('/api/policy/identity/2fa', {
            method: 'PATCH',
            body: JSON.stringify({ enabled }),
        });
    }

    /**
     * 사용자별 2FA 상태 조회
     */
    async getUsers2FAStatus(): Promise<Users2FAResponse> {
        return this.fetch<Users2FAResponse>('/api/policy/identity/2fa/users');
    }
}

export const policyApi = new PolicyApi();
