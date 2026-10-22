import asyncio, time
from pathlib import Path
from claw.config import Settings
from claw.tools.base import ToolContext, call_tool, load_all_tools

async def main():
    load_all_tools()
    ctx = ToolContext(settings=Settings(workspace=Path("/workspace/data")), auto_approve=True)
    t = time.time()
    res = await call_tool(
        "delegate",
        {
            "agent": "forecasting_specialist",
            "task": "Project the monthly units for the next 3 months and explain the uncertainty.",
            "dataset": "outputs/monthly_units.csv",
            "horizon": 3,
        },
        ctx,
    )
    print(f"elapsed {time.time()-t:.0f}s ok={res.ok}")
    print(res.output)
    print("data:", res.data)

asyncio.run(main())
