import React, { useState, useEffect } from 'react';
import { policyApi } from '../../services/policyApi';

interface Props {
    onUpdate?: () => void;
}

export const UrlBlockSettingsCard: React.FC<Props> = ({ onUpdate }) => {
    const [isLoading, setIsLoading] = useState(true);
    const [isSaving, setIsSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [success, setSuccess] = useState<string | null>(null);
    
    // Local state for editing
    const [blockedUrls, setBlockedUrls] = useState<string[]>([]);
    const [allowedUrls, setAllowedUrls] = useState<string[]>([]);
    const [newBlockedUrl, setNewBlockedUrl] = useState('');
    const [newAllowedUrl, setNewAllowedUrl] = useState('');
    const [hasChanges, setHasChanges] = useState(false);

    useEffect(() => {
        fetchSettings();
    }, []);

    const fetchSettings = async () => {
        setIsLoading(true);
        setError(null);
        try {
            const response = await policyApi.getUrlBlockSettings();
            if (response.success && response.data) {
                setBlockedUrls(response.data.blocked_urls);
                setAllowedUrls(response.data.allowed_urls);
            } else {
                setError(response.error || 'Failed to load settings');
            }
        } catch (err) {
            setError(err instanceof Error ? err.message : 'Failed to load settings');
        } finally {
            setIsLoading(false);
        }
    };

    const handleAddBlockedUrl = () => {
        if (newBlockedUrl.trim() && !blockedUrls.includes(newBlockedUrl.trim())) {
            setBlockedUrls([...blockedUrls, newBlockedUrl.trim()]);
            setNewBlockedUrl('');
            setHasChanges(true);
        }
    };

    const handleRemoveBlockedUrl = (url: string) => {
        setBlockedUrls(blockedUrls.filter(u => u !== url));
        setHasChanges(true);
    };

    const handleAddAllowedUrl = () => {
        if (newAllowedUrl.trim() && !allowedUrls.includes(newAllowedUrl.trim())) {
            setAllowedUrls([...allowedUrls, newAllowedUrl.trim()]);
            setNewAllowedUrl('');
            setHasChanges(true);
        }
    };

    const handleRemoveAllowedUrl = (url: string) => {
        setAllowedUrls(allowedUrls.filter(u => u !== url));
        setHasChanges(true);
    };

    const handleSave = async () => {
        setIsSaving(true);
        setError(null);
        setSuccess(null);
        try {
            const response = await policyApi.updateUrlBlockSettings({
                blocked_urls: blockedUrls,
                allowed_urls: allowedUrls,
            });
            if (response.success) {
                setSuccess('Settings saved successfully!');
                setHasChanges(false);
                onUpdate?.();
                setTimeout(() => setSuccess(null), 3000);
            } else {
                setError(response.error || 'Failed to save settings');
            }
        } catch (err) {
            setError(err instanceof Error ? err.message : 'Failed to save settings');
        } finally {
            setIsSaving(false);
        }
    };

    const handleKeyPress = (e: React.KeyboardEvent, type: 'blocked' | 'allowed') => {
        if (e.key === 'Enter') {
            e.preventDefault();
            if (type === 'blocked') {
                handleAddBlockedUrl();
            } else {
                handleAddAllowedUrl();
            }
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
                <span className="policy-card-title">🚫 URL Blocking</span>
                <span className={`policy-card-status ${blockedUrls.length > 0 ? 'enabled' : 'disabled'}`}>
                    {blockedUrls.length > 0 ? 'Active' : 'Inactive'}
                </span>
            </div>
            
            <p className="policy-card-description">
                특정 웹사이트에 대한 접근을 차단하거나 허용합니다.
                Chrome 브라우저와 ChromeOS에서 적용됩니다.
            </p>

            {error && <div className="error-message">⚠️ {error}</div>}
            {success && <div className="success-message">✅ {success}</div>}

            {/* Blocked URLs */}
            <div className="url-list-container">
                <div className="url-list-header">
                    <span className="url-list-title">차단된 URL</span>
                    <span className="url-list-count">{blockedUrls.length}</span>
                </div>
                
                <div className="url-list">
                    {blockedUrls.length === 0 ? (
                        <div className="empty-state">차단된 URL이 없습니다</div>
                    ) : (
                        blockedUrls.map((url, index) => (
                            <div key={index} className="url-item">
                                <span>{url}</span>
                                <button 
                                    className="url-item-remove"
                                    onClick={() => handleRemoveBlockedUrl(url)}
                                >
                                    ×
                                </button>
                            </div>
                        ))
                    )}
                </div>

                <div className="url-input-container">
                    <input
                        type="text"
                        className="url-input"
                        placeholder="차단할 URL 입력 (예: facebook.com)"
                        value={newBlockedUrl}
                        onChange={(e) => setNewBlockedUrl(e.target.value)}
                        onKeyPress={(e) => handleKeyPress(e, 'blocked')}
                    />
                    <button 
                        className="url-add-btn"
                        onClick={handleAddBlockedUrl}
                        disabled={!newBlockedUrl.trim()}
                    >
                        추가
                    </button>
                </div>
            </div>

            {/* Allowed URLs */}
            <div className="url-list-container" style={{ marginTop: '20px' }}>
                <div className="url-list-header">
                    <span className="url-list-title">허용된 URL</span>
                    <span className="url-list-count">{allowedUrls.length}</span>
                </div>
                
                <div className="url-list">
                    {allowedUrls.length === 0 ? (
                        <div className="empty-state">허용된 URL이 없습니다</div>
                    ) : (
                        allowedUrls.map((url, index) => (
                            <div key={index} className="url-item">
                                <span>{url}</span>
                                <button 
                                    className="url-item-remove"
                                    onClick={() => handleRemoveAllowedUrl(url)}
                                >
                                    ×
                                </button>
                            </div>
                        ))
                    )}
                </div>

                <div className="url-input-container">
                    <input
                        type="text"
                        className="url-input"
                        placeholder="허용할 URL 입력 (예: docs.google.com)"
                        value={newAllowedUrl}
                        onChange={(e) => setNewAllowedUrl(e.target.value)}
                        onKeyPress={(e) => handleKeyPress(e, 'allowed')}
                    />
                    <button 
                        className="url-add-btn"
                        onClick={handleAddAllowedUrl}
                        disabled={!newAllowedUrl.trim()}
                    >
                        추가
                    </button>
                </div>
            </div>

            <button 
                className="save-btn"
                onClick={handleSave}
                disabled={!hasChanges || isSaving}
            >
                {isSaving ? '저장 중...' : '설정 저장'}
            </button>
        </div>
    );
};
