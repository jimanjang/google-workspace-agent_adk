import React from 'react';
import type { AgentFailureRate } from '../../services/dashboardApi';
import './Dashboard.css';

interface AgentFailureRatesProps {
    agents: AgentFailureRate[];
    isLoading: boolean;
}

export const AgentFailureRates: React.FC<AgentFailureRatesProps> = ({
    agents,
    isLoading,
}) => {
    if (isLoading) {
        return (
            <div className="agent-failure-rates">
                <h3>📊 Agent Failure Rates</h3>
                <div className="loading-placeholder">
                    {[1, 2, 3].map((i) => (
                        <div key={i} className="skeleton-bar"></div>
                    ))}
                </div>
            </div>
        );
    }

    return (
        <div className="agent-failure-rates">
            <h3>📊 Agent Failure Rates</h3>
            {agents.length === 0 ? (
                <div className="empty-message">Agent 데이터가 없습니다</div>
            ) : (
                <div className="failure-list">
                    {agents.map((agent) => {
                        const percentage = (agent.failure_rate * 100).toFixed(1);
                        const barColor = agent.failure_rate > 0.2 
                            ? '#ff6b6b' 
                            : agent.failure_rate > 0.1 
                                ? '#ffa94d' 
                                : '#51cf66';
                        
                        return (
                            <div key={agent.agent_name} className="failure-item">
                                <div className="failure-header">
                                    <span className="agent-name">{agent.agent_name}</span>
                                    <span className="failure-stats">
                                        {percentage}% ({agent.failed_sessions}/{agent.total_sessions})
                                    </span>
                                </div>
                                <div className="failure-bar-bg">
                                    <div 
                                        className="failure-bar"
                                        style={{ 
                                            width: `${Math.min(agent.failure_rate * 100, 100)}%`,
                                            backgroundColor: barColor,
                                        }}
                                    ></div>
                                </div>
                            </div>
                        );
                    })}
                </div>
            )}
        </div>
    );
};
