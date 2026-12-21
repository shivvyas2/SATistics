"""
Authentication service - handles Supabase authentication
"""

import os
from typing import Dict, Optional
from datetime import datetime, timezone

import jwt
from jwt import PyJWKClient
from starlette.concurrency import run_in_threadpool
from supabase import Client

from src.utils.database import Database
from src.models.schemas import TERMS_VERSION, UserSignup, UserLogin

_verifier: Optional[Client] = None
_jwks_client: Optional[PyJWKClient] = None


def _token_verifier() -> Client:
    """A client that only checks tokens. It never signs in, so its own credentials never change"""
    global _verifier
    if _verifier is None:
        _verifier = Database.new_auth_client()
    return _verifier


def _auth_url() -> str:
    Database.get_client()  # loads backend/.env
    return (os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL") or "").rstrip("/") + "/auth/v1"


def _jwks() -> PyJWKClient:
    """Supabase's public signing keys, fetched once and kept for 10 minutes"""
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = PyJWKClient(f"{_auth_url()}/.well-known/jwks.json", lifespan=600, timeout=5)
    return _jwks_client


def _verify_locally(token: str) -> Dict:
    """
    Checks the token's signature against Supabase's public key, plus its expiry, audience and
    issuer, without a request to Supabase. Raises jwt.ExpiredSignatureError for an expired
    token and another jwt error when it can't decide (unknown key, other issuer)
    """
    key = _jwks().get_signing_key_from_jwt(token)
    claims = jwt.decode(
        token,
        key.key,
        algorithms=["ES256", "RS256"],
        audience="authenticated",
        issuer=_auth_url(),
        options={"require": ["exp", "sub"]},
    )
    return {"id": claims["sub"], "email": claims.get("email") or ""}


def session_tokens(session) -> Dict:
    """What the browser needs to keep a session going"""
    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "expires_at": session.expires_at,
    }


class AuthService:
    def __init__(self, db: Client):
        self.db = db
    
    async def signup(self, user_data: UserSignup) -> Dict:
        """Sign up a new user using Supabase Auth"""
        try:
            # Use Supabase auth.sign_up() which handles user creation
            # If email confirmation is disabled in Supabase, this will return a session
            response = await run_in_threadpool(Database.new_auth_client().auth.sign_up, {
                "email": user_data.email,
                "password": user_data.password,
                # Kept on the account as the record of consent
                "options": {"data": {
                    "accepted_terms_version": TERMS_VERSION,
                    "confirmed_age_13_plus": True,
                    "accepted_terms_at": datetime.now(timezone.utc).isoformat(),
                }},
            })
            
            if response.user:
                result = {
                    "success": True,
                    "user": {
                        "id": response.user.id,
                        "email": response.user.email,
                    },
                }
                
                # If email confirmation is disabled, a session is returned
                # In that case, we can return the access token for immediate login
                if response.session:
                    result.update(session_tokens(response.session))
                    result["message"] = "Account created successfully. You are now logged in."
                else:
                    result["message"] = "User created successfully. Please check your email to verify your account."
                
                return result
            else:
                return {
                    "success": False,
                    "error": "Failed to create user"
                }
        except Exception as e:
            raw = str(e)
            # Only known messages reach the user; anything else stays in the server log
            if "User already registered" in raw or "already exists" in raw.lower():
                error_msg = "An account with this email already exists"
            elif "rate limit" in raw.lower():
                error_msg = "Too many signup attempts. Please try again later."
            elif "password" in raw.lower():
                error_msg = "Choose a stronger password."
            else:
                print(f"Signup failed: {type(e).__name__}: {raw}")
                error_msg = "Could not create the account. Try again."
            return {
                "success": False,
                "error": error_msg
            }
    
    async def login(self, user_data: UserLogin) -> Dict:
        """Login user using Supabase Auth"""
        try:
            # Use Supabase auth.sign_in_with_password() which returns a session
            response = await run_in_threadpool(Database.new_auth_client().auth.sign_in_with_password, {
                "email": user_data.email,
                "password": user_data.password,
            })
            
            if response.user and response.session:
                return {
                    "success": True,
                    **session_tokens(response.session),
                    "user": {
                        "id": response.user.id,
                        "email": response.user.email,
                    }
                }
            else:
                return {
                    "success": False,
                    "error": "Invalid credentials"
                }
        except Exception as e:
            raw = str(e)
            if "Invalid login credentials" in raw:
                error_msg = "Invalid email or password"
            elif "Email not confirmed" in raw:
                error_msg = "Confirm your email first, then sign in."
            else:
                print(f"Login failed: {type(e).__name__}: {raw}")
                error_msg = "Could not sign in right now. Try again."
            return {
                "success": False,
                "error": error_msg
            }
    
    async def get_user(self, token: str, strict: bool = False) -> Optional[Dict]:
        """
        The user a token belongs to, or None if it isn't valid. Normally the signature is checked
        here, with no request to Supabase. strict=True asks Supabase, which also catches a session
        ended by logout before the token expires: use it for account deletion and data export
        """
        if not strict:
            try:
                return await run_in_threadpool(_verify_locally, token)
            except (jwt.ExpiredSignatureError, jwt.InvalidSignatureError):
                # A rotated key has a new key id and is fetched, so a bad signature is a forgery
                return None
            except jwt.PyJWTError as e:
                # Unknown key, legacy secret or another issuer: let Supabase decide
                print(f"Local token check skipped: {type(e).__name__}")
        try:
            response = await run_in_threadpool(_token_verifier().auth.get_user, token)
        except Exception as e:
            print(f"Token rejected: {type(e).__name__}")
            return None
        if not response or not response.user:
            return None
        return {"id": response.user.id, "email": response.user.email or ""}

    async def refresh(self, refresh_token: str) -> Optional[Dict]:
        """A new session from a refresh token, or None when the session has ended"""
        try:
            response = await run_in_threadpool(Database.new_auth_client().auth.refresh_session, refresh_token)
        except Exception as e:
            print(f"Session refresh failed: {type(e).__name__}")
            return None
        return session_tokens(response.session) if response and response.session else None

    async def logout(self, token: str) -> Dict:
        """Ends this session in Supabase, so its refresh token stops working"""
        if token:
            try:
                await run_in_threadpool(Database.new_auth_client().auth.admin.sign_out, token, "local")
            except Exception as e:
                # The browser drops its tokens either way
                print(f"Could not end the session in Supabase: {type(e).__name__}")
        return {"success": True, "message": "Logged out successfully"}
