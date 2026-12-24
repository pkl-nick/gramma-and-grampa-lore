"""
Azure credential and Azure OpenAI clients, keyless as in the Startups Data Agent.

Two clients, because the two APIs are reached differently:
  - get_gpt_client():  AzureOpenAI + Responses API, for every text call.
  - get_live_client(): the plain async client on /openai/v1, for live transcription.
    Azure's GA realtime endpoint takes no api-version, and AzureOpenAI always adds one.

Both are built on first use, so importing the app never signs in to Azure.
"""

import asyncio
import os
import threading

from openai import AsyncOpenAI, AzureOpenAI
from azure.identity import DefaultAzureCredential, ManagedIdentityCredential

from ..copilot.config import COPILOT_CONFIG

GPT_SCOPE = "https://cognitiveservices.azure.com/.default"
LIVE_SCOPE = "https://ai.azure.com/.default"

_lock = threading.RLock()
_credential = None
_gpt_client = None
_live_client = None


def get_azure_credential():
    """The app's managed identity in Azure, your own sign-in locally.

    Set AZURE_CLIENT_ID for a user-assigned identity; without it the App Service's
    system-assigned identity is used."""
    global _credential
    with _lock:
        if _credential is None:
            client_id = os.getenv("AZURE_CLIENT_ID")
            if client_id:
                _credential = ManagedIdentityCredential(client_id=client_id)
            elif os.getenv("WEBSITE_SITE_NAME"):
                _credential = DefaultAzureCredential()
            else:
                # Locally, skip the credentials that only add timeouts.
                _credential = DefaultAzureCredential(
                    exclude_managed_identity_credential=True,
                    exclude_environment_credential=True,
                    exclude_powershell_credential=True,
                    exclude_interactive_browser_credential=False,
                    interactive_browser_tenant_id=os.getenv("AZURE_TENANT_ID") or None,
                )
        return _credential


def _token(scope: str) -> str:
    # AZURE_TENANT_ID lets a laptop signed in to a work tenant reach a personal
    # subscription without changing the default `az` account.
    tenant = os.getenv("AZURE_TENANT_ID")
    return get_azure_credential().get_token(scope, **({"tenant_id": tenant} if tenant else {})).token


def aoai_configured() -> bool:
    return bool(COPILOT_CONFIG["azure_openai_endpoint"])


def _require(endpoint: str) -> str:
    if not endpoint:
        raise RuntimeError("AZURE_OPENAI_ENDPOINT is not set.")
    return endpoint


def get_gpt_client() -> AzureOpenAI:
    global _gpt_client
    with _lock:
        if _gpt_client is None:
            _gpt_client = AzureOpenAI(
                azure_endpoint=_require(COPILOT_CONFIG["azure_openai_endpoint"]),
                azure_ad_token_provider=lambda: _token(GPT_SCOPE),
                # >= 2025-03-01-preview is required for the Responses API.
                api_version="2025-04-01-preview",
            )
        return _gpt_client


def get_live_client() -> AsyncOpenAI:
    global _live_client
    with _lock:
        if _live_client is None:
            endpoint = _require(COPILOT_CONFIG["azure_openai_live_endpoint"])

            async def live_token() -> str:
                return await asyncio.to_thread(_token, LIVE_SCOPE)

            _live_client = AsyncOpenAI(
                api_key=live_token,       # called again for each new connection
                base_url=f"{endpoint}/openai/v1",
                websocket_base_url=f"{endpoint.replace('http', 'ws', 1)}/openai/v1",
            )
        return _live_client
