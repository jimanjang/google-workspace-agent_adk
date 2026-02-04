import React from 'react';
import type { SessionSummary } from '../../services/dashboardApi';
import './Dashboard.css';

interface SessionSummaryCardProps {
    summary: SessionSummary | null;
    isLoading: boolean;
}

export const SessionSummaryCard: React.FC<SessionSummaryCardProps> = ({
    summary,
    isLoading,
}) => {
    if (isLoading) {
        return (
            <div className="summary-cards">
                {[1, 2, 3, 4].map((i) => (
                    <div key={i} className="summary-card loading">
                        <div className="skeleton-text"></div>
                        <div className="skeleton-number"></div>
                    </div>
                ))}
            </div>
        );
    }

    if (!summary) {
        return (
            <div className="summary-cards">
                <div className="summary-card error">
                    <span>데이터를 불러올 수 없습니다</span>
                </div>
            </div>
        );
    }

    return (
        <div className="summary-cards">
            <div className="summary-card running">
                <div className="card-icon">🟢</div>
                <div className="card-content">
                    <div className="card-label">Running</div>
                    <div className="card-value">{summary.running}</div>
                </div>
            </div>
            <div className="summary-card stuck">
                <div className="card-icon">🟡</div>
                <div className="card-content">
                    <div className="card-label">Stuck</div>
                    <div className="card-value">{summary.stuck}</div>
                </div>
            </div>
            <div className="summary-card failed">
                <div className="card-icon">🔴</div>
                <div className="card-content">
                    <div className="card-label">Failed</div>
                    <div className="card-value">{summary.failed}</div>
                </div>
            </div>
            <div className="summary-card completed">
                <div className="card-icon">✅</div>
                <div className="card-content">
                    <div className="card-label">Completed</div>
                    <div className="card-value">{summary.completed}</div>
                </div>
            </div>
        </div>
    );
};
