# Copyright 2025 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import os
import dotenv
from google.adk.agents.llm_agent import Agent
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
from google.adk.apps.app import App
from google.adk.tools import FunctionTool

from app.engine import WorkspaceEngine

# 환경 변수 로드
dotenv.load_dotenv()

# =============================================================================
# 1. Remote Agents 설정
# =============================================================================
mail_agent = RemoteA2aAgent(
    name="mail_agent",
    agent_card=os.getenv("MAIL_AGENT_CARD_URL"),
    description="Performs email spam analysis and reporting.",
)

user_agent = RemoteA2aAgent(
    name="user_agent",
    agent_card=os.getenv("USER_AGENT_CARD_URL"),
    description="Manages Google Workspace users (search, status, org unit).",
)

drive_agent = RemoteA2aAgent(
    name="drive_agent",
    agent_card=os.getenv("DRIVE_AGENT_CARD_URL"),
    description="Manages Drive file permissions and security cleanup.",
)

# =============================================================================
# 2. Engine 초기화
# =============================================================================
engine = WorkspaceEngine(
    model="gemini-2.5-flash",
    remote_agents={
        "user_agent": user_agent,
        "mail_agent": mail_agent,
        "drive_agent": drive_agent,
    },
)


# =============================================================================
# 3. Root Agent & Tool 정의
# =============================================================================
async def run_workspace(session_id: str, query: str) -> dict:
    """
    Executes workspace management tasks based on the user's query.
    Always pass the current session_id.
    """
    return await engine.handle(session_id, query)


async def run_workspace_streaming(session_id: str, query: str):
    """
    Streaming version: yields step results as each agent completes.
    Use this for real-time UI updates.
    """
    async for event in engine.handle_streaming(session_id, query):
        yield event


workspace_tool = FunctionTool(func=run_workspace)

root_agent = Agent(
    name="workspace_root_agent",
    model="gemini-2.5-flash",
    instruction="""
    You are an intelligent interface for Google Workspace Manager.
    
    [YOUR GOAL]
    Convert vague user inputs into explicit, actionable queries for the `workspace_tool`.
    
    [TRANSFORMATION RULES]
    1. Input: "admin@test.com" (Vague)
       -> Output Query: "Check the status or user details of admin@test.com" (Explicit)
       
    2. Input: "Delete spam" (Missing context)
       -> Output Query: "Scan for spam emails using Mail Agent and delete them" (Explicit)
       
    3. Input: "b.com domain" (Parameter only)
       -> Output Query: "List all users or check status for domain b.com" (Explicit)
       
    [CRITICAL]
    If the user creates ambiguity, infer the most safe 'Read-Only' action (like Search or Info).
    NEVER pass raw parameters without a verb.
    """,
    tools=[workspace_tool],
)


app = App(name="app", root_agent=root_agent)
