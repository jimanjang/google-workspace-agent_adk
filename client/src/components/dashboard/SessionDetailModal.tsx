import React, { useEffect, useState } from 'react';
import type { SessionInfo } from '../../services/dashboardApi';
import { dashboardApi } from '../../services/dashboardApi';
import './Dashboard.css';

interface SessionDetailModalProps {
    sessionId: string | null;
    onClose: () => void;
}

export const SessionDetailModal: React.FC<SessionDetailModalProps> = ({ sessionId, onClose }) => {
    const [detail, setDetail] = useState<SessionInfo | null>(null);
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        if (!sessionId) return;

        const fetchDetail = async () => {
            setIsLoading(true);
            setError(null);
            try {
                const data = await dashboardApi.getSessionDetail(sessionId);
                setDetail(data);
            } catch (err) {
                console.error('Failed to fetch session detail:', err);
                setError(err instanceof Error ? err.message : 'Failed to load details');
            } finally {
                setIsLoading(false);
            }
        };

        fetchDetail();
    }, [sessionId]);

    if (!sessionId) return null;

    return (
        <div className="modal-overlay" onClick={onClose}>
            <div className="modal-content" onClick={(e) => e.stopPropagation()}>
                <div className="modal-header">
                    <h2>Session Details</h2>
                    <button className="close-btn" onClick={onClose}>&times;</button>
                </div>
                
                <div className="modal-body">
                    {isLoading && (
                        <div className="loading-state">
                            <div className="spinner"></div>
                            <p>Loading session details...</p>
                        </div>
                    )}

                    {error && (
                        <div className="error-message">
                            ❌ {error}
                        </div>
                    )}

                    {detail && (
                        <div className="detail-content">
                            <div className="detail-row">
                                <span className="detail-label">Session ID:</span>
                                <span className="detail-value">{detail.session_id}</span>
                            </div>
                            <div className="detail-row">
                                <span className="detail-label">Status:</span>
                                <span className="detail-value status-badge">{detail.status}</span>
                            </div>
                            <div className="detail-row">
                                <span className="detail-label">Agent:</span>
                                <span className="detail-value">{detail.agent}</span>
                            </div>
                            
                            <div className="json-viewer">
                                <h3>Raw Data</h3>
                                <pre>
                                    {JSON.stringify(detail.raw_data, null, 2)}
                                </pre>
                            </div>
                        </div>
                    )}
                </div>
            </div>
        </div>
    );
};
