import React, { useState, useEffect } from 'react';
import { policyApi } from '../../services/policyApi';
import type { TwoFactorSettings } from '../../services/policyApi';

interface Props {
    onUpdate?: () => void;
}

export const TwoFactorSettingsCard: React.FC<Props> = ({ onUpdate }) => {
    const [settings, setSettings] = useState<TwoFactorSettings | null>(null);
    const [isLoading, setIsLoading] = useState(true);
    const [isUpdating, setIsUpdating] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [success, setSuccess] = useState<string | null>(null);

    useEffect(() => {
        fetchSettings();
    }, []);

    const fetchSettings = async () => {
        setIsLoading(true);
        setError(null);
        try {
            const response = await policyApi.get2FASettings();
            if (response.success && response.data) {
                setSettings(response.data);
            } else {
                setError(response.error || 'Failed to load settings');
            }
        } catch (err) {
            setError(err instanceof Error ? err.message : 'Failed to load settings');
        } finally {
            setIsLoading(false);
        }
    };

    const handleToggle = async () => {
        if (!settings) return;
        
        setIsUpdating(true);
        setError(null);
        setSuccess(null);
        
        const newEnabled = !settings.enabled;
        
        try {
            const response = await policyApi.toggle2FA(newEnabled);
            if (response.success && response.data) {
                setSettings(response.data);
                setSuccess(`2FA enforcement ${newEnabled ? 'enabled' : 'disabled'} successfully!`);
                onUpdate?.();
                setTimeout(() => setSuccess(null), 3000);
            } else {
                setError(response.error || 'Failed to update settings');
            }
        } catch (err) {
            setError(err instanceof Error ? err.message : 'Failed to update settings');
        } finally {
            setIsUpdating(false);
        }
    };

    if (isLoading) {
        return (
            <div className="policy-card">
                <div className="loading-spinner"></div>
            </div>
        );
    }

    return (
        <div className="policy-card">
            <div className="policy-card-header">
                <span className="policy-card-title">🔐 2단계 인증 (2FA)</span>
                <span className={`policy-card-status ${settings?.enabled ? 'enabled' : 'disabled'}`}>
                    {settings?.enabled ? 'Enforced' : 'Not Enforced'}
                </span>
            </div>
            
            <p className="policy-card-description">
                조직 내 모든 사용자에게 2단계 인증(2FA)을 강제 적용합니다.
                보안 강화를 위해 모든 관리 계정에 2FA 활성화를 권장합니다.
            </p>

            {error && <div className="error-message">⚠️ {error}</div>}
            {success && <div className="success-message">✅ {success}</div>}

            <div className="toggle-container">
                <div 
                    className={`toggle-switch ${settings?.enabled ? 'active' : ''}`}
                    onClick={isUpdating ? undefined : handleToggle}
                    style={{ opacity: isUpdating ? 0.6 : 1, cursor: isUpdating ? 'wait' : 'pointer' }}
                />
                <span className="toggle-label">
                    {settings?.enabled 
                        ? '2FA 강제 적용 중' 
                        : '2FA 강제 적용 안 함'}
                </span>
            </div>

            {settings?.org_unit_path && (
                <div style={{ marginTop: '16px', fontSize: '13px', color: '#a0a0a0' }}>
                    📁 조직 단위: {settings.org_unit_path}
                </div>
            )}
        </div>
    );
};
