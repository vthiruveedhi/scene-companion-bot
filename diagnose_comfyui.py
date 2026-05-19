#!/usr/bin/env python3
"""
ComfyUI Connection Diagnostic Tool
Helps identify why ComfyUI is not accessible
"""
import asyncio
import httpx
import socket
import json
from urllib.parse import urlparse

async def diagnose():
    print("=" * 70)
    print("ComfyUI CONNECTION DIAGNOSTIC")
    print("=" * 70)
    print()
    
    # Test configuration
    COMFYUI_HOST = "127.0.0.1"
    COMFYUI_PORT = 8188
    COMFYUI_URL = f"http://{COMFYUI_HOST}:{COMFYUI_PORT}"
    
    print(f"Target URL: {COMFYUI_URL}")
    print()
    
    # Step 1: Check if host is reachable
    print("STEP 1: Checking if host is reachable...")
    try:
        socket.gethostbyname(COMFYUI_HOST)
        print(f"  ✓ Host '{COMFYUI_HOST}' is reachable (DNS OK)")
    except socket.gaierror as e:
        print(f"  ✗ Cannot resolve host '{COMFYUI_HOST}': {e}")
        return
    print()
    
    # Step 2: Check if port is open
    print(f"STEP 2: Checking if port {COMFYUI_PORT} is open...")
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2)
        result = sock.connect_ex((COMFYUI_HOST, COMFYUI_PORT))
        sock.close()
        if result == 0:
            print(f"  ✓ Port {COMFYUI_PORT} is OPEN (ComfyUI might be running)")
        else:
            print(f"  ✗ Port {COMFYUI_PORT} is CLOSED/UNREACHABLE")
            print(f"     ComfyUI is NOT running on {COMFYUI_URL}")
            print()
            print("SOLUTION: Start ComfyUI")
            print("  - If you have ComfyUI installed, run: python main.py")
            print("  - Or through the desktop app if available")
            return
    except Exception as e:
        print(f"  ✗ Error checking port: {e}")
        return
    print()
    
    # Step 3: Try HTTP connection
    print(f"STEP 3: Testing HTTP connection...")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            try:
                response = await client.get(f"{COMFYUI_URL}/system_stats")
                print(f"  ✓ HTTP GET /system_stats returned {response.status_code}")
                if response.status_code == 200:
                    print(f"     ComfyUI is RUNNING and responding!")
                    try:
                        data = response.json()
                        print(f"     System info: {json.dumps(data, indent=2)[:200]}...")
                    except:
                        pass
                return  # Success!
            except httpx.ConnectError as e:
                print(f"  ✗ HTTP Connection Error: {e}")
            except httpx.TimeoutException:
                print(f"  ✗ HTTP Timeout (ComfyUI is slow or not responding)")
            except Exception as e:
                print(f"  ✗ HTTP Error: {e}")
    except Exception as e:
        print(f"  ✗ Failed to create HTTP client: {e}")
    
    print()
    print("=" * 70)
    print("TROUBLESHOOTING:")
    print("=" * 70)
    print()
    print("1. CHECK IF ComfyUI IS RUNNING:")
    print("   - Open http://127.0.0.1:8000 in your browser")
    print("   - You should see the ComfyUI interface")
    print()
    print("2. IF ComfyUI IS ON A DIFFERENT PORT:")
    print("   - Set environment variables before starting chat server:")
    print("     set COMFYUI_HOST=127.0.0.1")
    print("     set COMFYUI_PORT=xxxxx  (replace xxxxx with your port)")
    print()
    print("3. IF ComfyUI IS ON A DIFFERENT MACHINE:")
    print("   - Set environment variables:")
    print("     set COMFYUI_HOST=192.168.1.100  (replace with ComfyUI IP)")
    print("     set COMFYUI_PORT=8000")
    print()
    print("4. CONFIGURE AND START CHAT SERVER:")
    print("   - Run: .venv\\Scripts\\python.exe -m uvicorn custom_chat_app.server:app --host 127.0.0.1 --port 8000")
    print()

if __name__ == "__main__":
    asyncio.run(diagnose())
