import asyncio
import selectors
import sys

if sys.platform == "win32":
    asyncio.set_event_loop_policy(
        asyncio.WindowsSelectorEventLoopPolicy()
    )

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "artifex.main:app",
        host="0.0.0.0",
        port=8001,
        reload=True,
    )
