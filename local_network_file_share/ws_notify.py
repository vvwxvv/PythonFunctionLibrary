import asyncio
import websockets


async def websocket_handler(websocket, node):
    """Handle an incoming WebSocket connection."""
    node.ws_clients.add(websocket)
    try:
        async for message in websocket:
            pass  # clients only receive; they don't send
    except Exception:
        pass
    finally:
        node.ws_clients.discard(websocket)
        print("[WebSocket] Client disconnected")


async def start_ws_async(node):
    # Store the running event loop so GalleryNode.notify_all() can
    # schedule async sends from non-async (Flask/thread) context
    node.ws_loop = asyncio.get_event_loop()

    server = await websockets.serve(
        lambda ws: websocket_handler(ws, node),
        host="0.0.0.0",
        port=node.ws_port,
    )
    print(f"[WebSocket] WebSocket server started on ws://{node.ip}:{node.ws_port}")
    await server.wait_closed()


def start_ws(node):
    """Entry point called from GalleryNode.start() — runs in its own thread."""
    asyncio.run(start_ws_async(node))