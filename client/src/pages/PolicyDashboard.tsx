import React from 'react';
import { useNavigate } from 'react-router-dom';
import { UrlBlockSettingsCard } from '../components/policy/UrlBlockSettings';
import { TwoFactorSettingsCard } from '../components/policy/TwoFactorSettings';
import '../components/policy/Policy.css';

const PolicyDashboard: React.FC = () => {
    const navigate = useNavigate();

    const handleBack = () => {
        navigate('/');
    };

    return (
        <div className="policy-dashboard">
            <header className="policy-header">
                <h1>⚙️ Policy Dashboard</h1>
                <button className="back-btn" onClick={handleBack}>
                    ← Back to Chat
                </button>
            </header>

            <div className="policy-sections">
                {/* Chrome Policy Section */}
                <section className="policy-section">
                    <h2>🌐 Chrome Policy</h2>
                    <p style={{ color: '#a0a0a0', marginBottom: '20px', fontSize: '14px' }}>
                        Chrome 브라우저와 ChromeOS 기기의 정책을 관리합니다.
                    </p>
                    <div className="policy-cards">
                        <UrlBlockSettingsCard />
                    </div>
                </section>

                {/* Cloud Identity Section */}
                <section className="policy-section">
                    <h2>🔒 Cloud Identity Policy</h2>
                    <p style={{ color: '#a0a0a0', marginBottom: '20px', fontSize: '14px' }}>
                        Google Workspace 사용자 계정 및 접근 권한을 관리합니다.
                    </p>
                    <div className="policy-cards">
                        <TwoFactorSettingsCard />
                    </div>
                </section>

                {/* Coming Soon Section */}
                <section className="policy-section" style={{ opacity: 0.6 }}>
                    <h2>🔜 Coming Soon</h2>
                    <p style={{ color: '#a0a0a0', marginBottom: '20px', fontSize: '14px' }}>
                        향후 추가될 기능들입니다.
                    </p>
                    <div className="policy-cards">
                        <div className="policy-card">
                            <div className="policy-card-header">
                                <span className="policy-card-title">📦 확장 프로그램 관리</span>
                                <span className="policy-card-status disabled">Coming Soon</span>
                            </div>
                            <p className="policy-card-description">
                                확장 프로그램 강제 설치 및 차단을 관리합니다.
                            </p>
                        </div>
                        
                        <div className="policy-card">
                            <div className="policy-card-header">
                                <span className="policy-card-title">🎥 하드웨어 접근 제어</span>
                                <span className="policy-card-status disabled">Coming Soon</span>
                            </div>
                            <p className="policy-card-description">
                                카메라, 마이크, USB 포트 등의 접근 권한을 관리합니다.
                            </p>
                        </div>

                        <div className="policy-card">
                            <div className="policy-card-header">
                                <span className="policy-card-title">🌍 상황별 접근 제어</span>
                                <span className="policy-card-status disabled">Coming Soon</span>
                            </div>
                            <p className="policy-card-description">
                                IP 대역, 기기 상태 등에 따른 조건부 접근을 관리합니다.
                            </p>
                        </div>
                    </div>
                </section>
            </div>
        </div>
    );
};

export default PolicyDashboard;
