import React from 'react';
import type { RecentError } from '../../services/dashboardApi';
import './Dashboard.css';

interface RecentErrorsProps {
    errors: RecentError[];
    isLoading: boolean;
}

const formatTime = (dateStr?: string): string => {
    if (!dateStr) return '--:--';
    const date = new Date(dateStr);
    return date.toLocaleTimeString('ko-KR', { 
        hour: '2-digit', 
        minute: '2-digit' 
    });
};

export const RecentErrors: React.FC<RecentErrorsProps> = ({ errors, isLoading }) => {
    if (isLoading) {
        return (
            <div className="recent-errors">
                <h3>⚠️ Recent Errors</h3>
                <div className="loading-placeholder">
                    {[1, 2, 3].map((i) => (
                        <div key={i} className="skeleton-error"></div>
                    ))}
                </div>
            </div>
        );
    }

    return (
        <div className="recent-errors">
            <h3>⚠️ Recent Errors ({errors.length})</h3>
            {errors.length === 0 ? (
                <div className="empty-message success">
                    🎉 최근 에러가 없습니다
                </div>
            ) : (
                <div className="error-list">
                    {errors.map((error, index) => (
                        <div key={`${error.session_id}-${index}`} className="error-item">
                            <div className="error-header">
                                <span className="error-time">[{formatTime(error.timestamp)}]</span>
                                <span className="error-agent">{error.agent}</span>
                            </div>
                            <div className="error-message">{error.message}</div>
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
};
