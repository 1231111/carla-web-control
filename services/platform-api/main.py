"""S1 management API. Importing the entry point never starts a server or opens Run data."""


def main():
    import uvicorn
    from app.main import app

    uvicorn.run(app, host="127.0.0.1", port=8000, workers=1, proxy_headers=False, server_header=False)


if __name__ == "__main__":
    main()
