import webview
from threading import Thread
from app import app, socketio
import time

def run_server():
    # We run the Flask-SocketIO server with use_reloader=False to prevent issues in the thread
    socketio.run(app, host='127.0.0.1', port=5000, debug=False, use_reloader=False)

if __name__ == '__main__':
    # Start the local web server in a separate background thread
    server_thread = Thread(target=run_server)
    server_thread.daemon = True
    server_thread.start()

    # Give the server a second to start up
    time.sleep(1)

    # Launch a completely native Desktop GUI Window (no browser tabs or URL bars)
    webview.create_window(
        'Smart Forest Control Room', 
        'http://127.0.0.1:5000', 
        width=1280, 
        height=800,
        background_color='#1a1a2e'
    )
    
    # Start the desktop application loop
    webview.start()
