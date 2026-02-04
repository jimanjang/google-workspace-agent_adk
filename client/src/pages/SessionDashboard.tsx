import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { dashboardApi } from '../services/dashboardApi';
import type { 
    SessionSummary, 
    SessionInfo,
    AgentFailureRate,
    RecentError 
} from '../services/dashboardApi';
import { SessionSummaryCard } from '../components/dashboard/SessionSummaryCard';
import { SessionList } from '../components/dashboard/SessionList';
import { AgentFailureRates } from '../components/dashboard/AgentFailureRates';
import { RecentErrors } from '../components/dashboard/RecentErrors';
import { SessionDetailModal } from '../components/dashboard/SessionDetailModal';
import '../components/dashboard/Dashboard.css';

const SessionDashboard: React.FC = () => {
    const navigate = useNavigate();
    const [isLoading, setIsLoading] = useState(true);
    const [isSyncing, setIsSyncing] = useState(false);
    const [lastSync, setLastSync] = useState<Date | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);

    // Data states
    const [summary, setSummary] = useState<SessionSummary | null>(null);
    const [sessions, setSessions] = useState<SessionInfo[]>([]);
    const [agentRates, setAgentRates] = useState<AgentFailureRate[]>([]);
    const [recentErrors, setRecentErrors] = useState<RecentError[]>([]);

    const fetchAllData = useCallback(async () => {
        setError(null);
        try {
            const [summaryData, sessionsData, ratesData, errorsData] = await Promise.all([
                dashboardApi.getSessionSummary(),
                dashboardApi.getSessions(undefined, undefined, 50),
                dashboardApi.getAgentFailureRates(),
                dashboardApi.getRecentErrors(20),
            ]);

            setSummary(summaryData);
            setSessions(sessionsData.sessions);
            setAgentRates(ratesData.agents);
            setRecentErrors(errorsData.errors);
            setLastSync(new Date());
        } catch (err) {
            console.error('Failed to fetch dashboard data:', err);
            setError(err instanceof Error ? err.message : 'Failed to load data');
        }
    }, []);

    // Initial load
    useEffect(() => {
        const loadData = async () => {
            setIsLoading(true);
            await fetchAllData();
            setIsLoading(false);
        };
        loadData();
    }, [fetchAllData]);

    // Sync button handler
    const handleSync = async () => {
        setIsSyncing(true);
        await fetchAllData();
        setIsSyncing(false);
    };

    const handleBack = () => {
        navigate('/');
    };

    // Delete session handler
    const handleDeleteSession = async (sessionId: string) => {
        try {
            const result = await dashboardApi.deleteSession(sessionId);
            if (result.success) {
                // Refresh data after deletion
                await fetchAllData();
                if (selectedSessionId === sessionId) {
                    setSelectedSessionId(null);
                }
            } else {
                setError(result.error || 'Failed to delete session');
            }
        } catch (err) {
            console.error('Failed to delete session:', err);
            setError(err instanceof Error ? err.message : 'Failed to delete session');
        }
    };

    // Delete all sessions handler
    const handleDeleteAllSessions = async () => {
        try {
            const result = await dashboardApi.deleteAllSessions();
            if (result.success) {
                // Refresh data after deletion
                await fetchAllData();
                setSelectedSessionId(null);
            } else {
                setError(result.error || 'Failed to delete all sessions');
            }
        } catch (err) {
            console.error('Failed to delete all sessions:', err);
            setError(err instanceof Error ? err.message : 'Failed to delete all sessions');
        }
    };

    const handleSessionClick = (sessionId: string) => {
        setSelectedSessionId(sessionId);
    };

    const handleCloseModal = () => {
        setSelectedSessionId(null);
    };

    const formatLastSync = (date: Date | null): string => {
        if (!date) return '-';
        return date.toLocaleTimeString('ko-KR', {
            hour: '2-digit',
            minute: '2-digit',
            second: '2-digit',
        });
    };

    return (
        <div className="dashboard-container">
            <header className="dashboard-header">
                <h1>📊 Session Dashboard</h1>
                <div className="header-actions">
                    <button 
                        className={`sync-btn ${isSyncing ? 'syncing' : ''}`}
                        onClick={handleSync}
                        disabled={isSyncing}
                    >
                        <span className="sync-icon">🔄</span>
                        {isSyncing ? 'Syncing...' : 'Sync'}
                    </button>
                    <button className="back-btn" onClick={handleBack}>
                        ← Back
                    </button>
                </div>
            </header>

            {error && (
                <div className="error-banner" style={{
                    background: 'rgba(255, 107, 107, 0.2)',
                    border: '1px solid #ff6b6b',
                    borderRadius: '8px',
                    padding: '16px',
                    marginBottom: '24px',
                    color: '#ff6b6b',
                }}>
                    ⚠️ {error}
                    <p style={{ fontSize: '13px', marginTop: '8px', opacity: 0.8 }}>
                        백엔드 서버가 실행 중인지 확인해주세요: <code>http://localhost:8090</code>
                    </p>
                </div>
            )}

            <SessionSummaryCard summary={summary} isLoading={isLoading} />

            <div className="dashboard-grid">
                <SessionList 
                    sessions={sessions} 
                    isLoading={isLoading}
                    onDeleteSession={handleDeleteSession}
                    onDeleteAllSessions={handleDeleteAllSessions}
                    onSessionClick={handleSessionClick}
                />
                
                <div className="dashboard-row">
                    <AgentFailureRates agents={agentRates} isLoading={isLoading} />
                    <RecentErrors errors={recentErrors} isLoading={isLoading} />
                </div>
            </div>

            <div className="last-sync">
                Last synced: {formatLastSync(lastSync)}
            </div>

            {selectedSessionId && (
                <SessionDetailModal 
                    sessionId={selectedSessionId} 
                    onClose={handleCloseModal} 
                />
            )}
        </div>
    );
};

export default SessionDashboard;

