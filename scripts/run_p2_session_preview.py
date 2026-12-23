"""Isolated loopback authentication UI fixture; contains no clinical workspace."""
import argparse
from pathlib import Path
from p0_runtime import ROOT, isolated_runtime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8002)
    parser.add_argument("--frontend-dist", default=str(ROOT / "artifacts/P2-04/session-application-build"))
    args = parser.parse_args()
    frontend = Path(args.frontend_dist).resolve(strict=True)
    if not frontend.is_relative_to((ROOT / "artifacts/P2-04").resolve()):
        raise ValueError("Fixture build must be under artifacts/P2-04")
    with isolated_runtime("P2-04/session-runtime") as (_, isolated):
        from src.dental_detection.password_store import PasswordStore
        from src.dental_detection.login_service import LoginService
        from src.dental_detection.api.app import create_app
        from src.dental_detection.api.config import ApiConfig
        import uvicorn
        passwords = PasswordStore(isolated / "security/password.json")
        # Public synthetic fixture credential; never a user password.
        passwords.initialize("fixture-owner", "p2-fixture-password-only")
        config = ApiConfig(port=args.port, frontend_dist=str(frontend))
        app = create_app(config, login_service=LoginService(passwords))
        print("Isolated session fixture: no patients, uploads or clinical data configured", flush=True)
        uvicorn.run(app, host=config.host, port=config.port, workers=1, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
