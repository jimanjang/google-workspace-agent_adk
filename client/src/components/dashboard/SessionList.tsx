import React from 'react';
import type { SessionInfo } from '../../services/dashboardApi';
import './Dashboard.css';

interface SessionListProps {
    sessions: SessionInfo[];
    isLoading: boolean;
    onDeleteSession?: (sessionId: string) => void;
    onDeleteAllSessions?: () => void;
    onSessionClick?: (sessionId: string) => void;
}

const formatTimeAgo = (dateStr?: string): string => {
    if (!dateStr) return '-';
    const date = new Date(dateStr);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    
    if (diffMins < 1) return '방금 전';
    if (diffMins < 60) return `${diffMins}분 전`;
    
    const diffHours = Math.floor(diffMins / 60);
    if (diffHours < 24) return `${diffHours}시간 전`;
    
    const diffDays = Math.floor(diffHours / 24);
    return `${diffDays}일 전`;
};

const getStatusBadge = (status: string, isStuck: boolean): { emoji: string; className: string; label: string } => {
    if (isStuck) {
        return { emoji: '🟡', className: 'status-stuck', label: 'Stuck' };
    }
    switch (status) {
        case 'running':
            return { emoji: '🟢', className: 'status-running', label: 'Running' };
        case 'error':
        case 'fail':
            return { emoji: '🔴', className: 'status-failed', label: 'Failed' };
        case 'completed':
            return { emoji: '✅', className: 'status-completed', label: 'Completed' };
        case 'need_info':
            return { emoji: '🟠', className: 'status-need-info', label: 'Need Info' };
        default:
            return { emoji: '⚪', className: 'status-unknown', label: status };
    }
};

export const SessionList: React.FC<SessionListProps> = ({ 
    sessions, 
    isLoading, 
    onDeleteSession,
    onDeleteAllSessions,
    onSessionClick
}) => {
    const handleDelete = (sessionId: string, e: React.MouseEvent) => {
        e.stopPropagation();
        if (onDeleteSession && window.confirm(`세션 "${sessionId}"을(를) 삭제하시겠습니까?`)) {
            onDeleteSession(sessionId);
        }
    };

    const handleDeleteAll = () => {
        if (onDeleteAllSessions && window.confirm('모든 세션을 삭제하시겠습니까? 이 작업은 되돌릴 수 없습니다.')) {
            onDeleteAllSessions();
        }
    };

    if (isLoading) {
        return (
            <div className="session-list">
                <h3>📋 Sessions</h3>
                <div className="session-table loading">
                    {[1, 2, 3, 4, 5].map((i) => (
                        <div key={i} className="session-row skeleton">
                            <div className="skeleton-text"></div>
                        </div>
                    ))}
                </div>
            </div>
        );
    }

    return (
        <div className="session-list">
            <div className="session-list-header">
                <h3>📋 Sessions ({sessions.length})</h3>
                {sessions.length > 0 && onDeleteAllSessions && (
                    <button 
                        className="delete-all-btn"
                        onClick={handleDeleteAll}
                        title="모든 세션 삭제"
                    >
                        🗑️ Delete All
                    </button>
                )}
            </div>
            {sessions.length === 0 ? (
                <div className="empty-message">세션이 없습니다</div>
            ) : (
                <div className="session-table">
                    <div className="session-header">
                        <div className="col-id">Session ID</div>
                        <div className="col-status">Status</div>
                        <div className="col-agent">Agent</div>
                        <div className="col-time">Updated</div>
                        {onDeleteSession && <div className="col-action">Action</div>}
                    </div>
                    {sessions.map((session) => {
                        const statusBadge = getStatusBadge(session.status, session.is_stuck);
                        const isHighlighted = session.is_stuck || session.status === 'error' || session.status === 'fail';
                        
                        return (
                            <div 
                                key={session.session_id} 
                                className={`session-row ${isHighlighted ? 'highlighted' : ''} ${onSessionClick ? 'clickable' : ''}`}
                                title={session.message || ''}
                                onClick={() => onSessionClick && onSessionClick(session.session_id)}
                            >
                                <div className="col-id">
                                    <code>{session.session_id.slice(0, 12)}...</code>
                                </div>
                                <div className="col-status">
                                    <span className={`status-badge ${statusBadge.className}`}>
                                        {statusBadge.emoji} {statusBadge.label}
                                    </span>
                                </div>
                                <div className="col-agent">{session.agent || '-'}</div>
                                <div className="col-time">{formatTimeAgo(session.updated_at)}</div>
                                {onDeleteSession && (
                                    <div className="col-action">
                                        <button 
                                            className="delete-btn"
                                            onClick={(e) => handleDelete(session.session_id, e)}
                                            title="세션 삭제"
                                        >
                                            🗑️
                                        </button>
                                    </div>
                                )}
                            </div>
                        );
                    })}
                </div>
            )}
        </div>
    );
};

