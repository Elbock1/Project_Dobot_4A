import time
import traceback
from typing import Literal

from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_ollama import ChatOllama
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

# Modular imports (homing.py stays completely untouched)
import homing
import movement


# --- 1. Pydantic Schemas ---

class HomeRobotInput(BaseModel):
    """No LLM inputs: port and timing stay deterministic in code."""
    pass


class MoveRobotInput(BaseModel):
    direction: Literal["left", "right", "forward", "backward", "up", "down"] = Field(
        description=(
            "Direction to move the robot arm: "
            "'left' (base left / J1+), 'right' (base right / J1-), "
            "'forward' (rear arm forward / J2+), 'backward' (rear arm back / J2-), "
            "'up' (forearm up / J3-), 'down' (forearm down / J3+)."
        )
    )
    duration: float = Field(
        default=1.0,
        ge=0.2,
        le=3.0,
        description="How many seconds to move (between 0.2 and 3.0, default 1.0).",
    )


class RobotActionResult(BaseModel):
    success: bool
    action: str
    port: str
    message: str


# --- 2. Tools ---

@tool("home_robot_arm", args_schema=HomeRobotInput)
def home_robot_arm() -> str:
    """
    Physically homes (calibrates / initializes) the Dobot Magician robot arm.
    Use whenever the user asks to home, calibrate, reset, or initialize the arm or hand.
    """
    port = homing.PORT
    print("\n================ [TOOL: home_robot_arm] ================", flush=True)
    bot = None
    try:
        bot = movement.open_dobot()
        print("[TOOL] Calling homing.run_homing(bot)...", flush=True)
        homing.run_homing(bot)

        print("[TOOL] Waiting 20s for physical homing to complete...", flush=True)
        time.sleep(20)

        print("[TOOL] Homing completed.", flush=True)
        return RobotActionResult(
            success=True,
            action="home",
            port=port,
            message=f"Dobot Magician on {port} finished homing successfully.",
        ).model_dump_json()

    except Exception as e:
        print(f"[TOOL] EXCEPTION ({type(e).__name__}): {e}", flush=True)
        traceback.print_exc()
        return RobotActionResult(
            success=False,
            action="home",
            port=port,
            message=f"Homing failed on {port}: {e}",
        ).model_dump_json()
    finally:
        if bot is not None:
            print("[TOOL] Closing Dobot connection...", flush=True)
            bot.close()
        print("========================================================\n", flush=True)


@tool("move_robot_arm", args_schema=MoveRobotInput)
def move_robot_arm(
    direction: Literal["left", "right", "forward", "backward", "up", "down"],
    duration: float = 1.0,
) -> str:
    """
    Moves the Dobot Magician robot arm in a specific direction (left, right, forward, backward, up, down)
    for a short duration and then stops automatically.
    """
    port = homing.PORT
    print("\n================ [TOOL: move_robot_arm] ================", flush=True)
    print(f"[TOOL] direction={direction!r}, duration={duration!r}, port={port!r}", flush=True)
    try:
        msg = movement.jog_move(direction=direction, duration=duration)
        return RobotActionResult(
            success=True,
            action=f"move_{direction}",
            port=port,
            message=msg,
        ).model_dump_json()
    except Exception as e:
        print(f"[TOOL] EXCEPTION ({type(e).__name__}): {e}", flush=True)
        traceback.print_exc()
        return RobotActionResult(
            success=False,
            action=f"move_{direction}",
            port=port,
            message=f"Move failed on {port}: {e}",
        ).model_dump_json()
    finally:
        print("========================================================\n", flush=True)


# --- 3. LangGraph Agent ---

TOOLS = [home_robot_arm, move_robot_arm]

SYSTEM_PROMPT = SystemMessage(
    content=(
        "You are a robotics assistant controlling a Dobot Magician robotic arm.\n"
        "- To home, calibrate, or initialize the arm: call `home_robot_arm`.\n"
        "- To move the arm left, right, forward, backward, up, or down: call `move_robot_arm`.\n"
        "- If the user requests multiple moves (e.g. 'move left then up'), call `move_robot_arm` for each step.\n"
        "- Never claim an action succeeded unless the tool returned success=true."
    )
)

llm = ChatOllama(
    model="robot-arm:latest",
    temperature=0,
).bind_tools(TOOLS)


def assistant_node(state: MessagesState):
    print("\n[GRAPH] Entering assistant_node...", flush=True)
    response = llm.invoke([SYSTEM_PROMPT, *state["messages"]])
    print(f"[GRAPH] LLM tool_calls -> {response.tool_calls}", flush=True)
    if response.content:
        print(f"[GRAPH] LLM text content -> {response.content!r}", flush=True)
    return {"messages": [response]}


def build_agent():
    graph = StateGraph(MessagesState)
    graph.add_node("assistant", assistant_node)
    graph.add_node("tools", ToolNode(TOOLS))

    graph.add_edge(START, "assistant")
    graph.add_conditional_edges("assistant", tools_condition)
    graph.add_edge("tools", "assistant")

    return graph.compile(checkpointer=MemorySaver())


# --- 4. Interactive Loop ---

if __name__ == "__main__":
    agent = build_agent()
    config = {"configurable": {"thread_id": "dobot-session-1"}}

    print("Robot Arm Agent ready (type 'exit' to quit).", flush=True)
    while True:
        user_input = input("\nYou: ").strip()
        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit"}:
            break

        result = agent.invoke(
            {"messages": [HumanMessage(content=user_input)]},
            config=config,
        )
        print(f"\nAgent: {result['messages'][-1].content}", flush=True)