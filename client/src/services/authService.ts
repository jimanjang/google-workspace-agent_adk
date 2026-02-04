/**
 * OAuth Authentication Service
 * Works with backend OAuth endpoints for secure authentication
 */

export interface UserInfo {
    email: string;
    name: string;
    picture: string;
    isAdmin: boolean;
}

export class AuthService {
    private baseUrl: string;
    private userInfo: UserInfo | null = null;

    constructor(baseUrl: string) {
        this.baseUrl = baseUrl;
    }

    /**
     * Start OAuth login flow by redirecting to backend
     */
    login(): void {
        // Get current origin (client URL) to redirect back after login
        const currentOrigin = window.location.origin;

        // Redirect to backend OAuth login endpoint with origin parameter
        window.location.href = `${this.baseUrl}/auth/login?origin=${encodeURIComponent(currentOrigin)}`;
    }

    /**
     * Sign out
     */
    async signOut(): Promise<void> {
        try {
            await fetch(`${this.baseUrl}/auth/logout`, {
                method: 'POST',
                credentials: 'include', // Include session cookie
            });
            this.userInfo = null;
            localStorage.removeItem('user_info'); // Clear localStorage
        } catch (error) {
            console.error('Error during sign out:', error);
        }
    }

    /**
     * Check authentication status by calling backend
     */
    async checkAuth(): Promise<boolean> {
        // First check localStorage
        const storedUser = localStorage.getItem('user_info');
        if (storedUser) {
            try {
                this.userInfo = JSON.parse(storedUser);
                return true;
            } catch (error) {
                console.error('Error parsing stored user info:', error);
                localStorage.removeItem('user_info');
            }
        }

        // Fallback to backend check (for session-based auth)
        try {
            const response = await fetch(`${this.baseUrl}/auth/status`, {
                credentials: 'include', // Include session cookie
            });

            if (response.ok) {
                const data = await response.json();
                this.userInfo = data.user || null;

                // Store in localStorage
                if (this.userInfo) {
                    localStorage.setItem('user_info', JSON.stringify(this.userInfo));
                }

                return data.authenticated === true;
            }

            this.userInfo = null;
            return false;
        } catch (error) {
            console.error('Error checking auth status:', error);
            this.userInfo = null;
            return false;
        }
    }

    /**
     * Get current user info
     */
    getUserInfo(): UserInfo | null {
        return this.userInfo;
    }

    /**
     * Exchange temporary auth token for user info
     * Called after OAuth redirect with auth_token parameter
     */
    async exchangeToken(token: string): Promise<boolean> {
        try {
            const response = await fetch(`${this.baseUrl}/auth/exchange-token`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                credentials: 'include', // Include session cookie
                body: JSON.stringify({ token }),
            });

            if (response.ok) {
                const data = await response.json();
                this.userInfo = data.user || null;

                // Store in localStorage for persistence
                if (this.userInfo) {
                    localStorage.setItem('user_info', JSON.stringify(this.userInfo));
                }

                return data.authenticated === true;
            }

            this.userInfo = null;
            return false;
        } catch (error) {
            console.error('Error exchanging token:', error);
            this.userInfo = null;
            return false;
        }
    }
}

// Create singleton instance
const backendUrl = import.meta.env.VITE_AGENT_URL;

export const authService = new AuthService(backendUrl);

export default AuthService;
