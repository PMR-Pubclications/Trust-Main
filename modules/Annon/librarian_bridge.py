
from bottom_to_top import build_default_bottom_to_top_search
from librarian import Librarian
from onion_search import OnionSearchEngine

b2t_search = build_default_bottom_to_top_search(local_data_dir=data_dir)
onion = OnionSearchEngine(base_search_fn=b2t_search, cutoff_year=1710)

bot = Librarian(
    drive_adapter=drive_storage,
    bottom_to_top_search_fn=onion.peel_and_search,
    direct_translate_fn=direct_translate_fn,
)



import importlib.util
from pathlib import Path
from annon_responder import AnnonFirstResponder

repo_root = Path(__file__).resolve().parents[2]


def get_drive_credentials():
    spec = importlib.util.spec_from_file_location(
        "trust_shell_onboarding",
        str(repo_root / "Trust-Shell" / "onboarding.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    onboarding = mod.TrustShellOnboarding(
        client_secrets_path=repo_root / "Trust-Shell" / "credentials" / "google_client_secret.json",
        token_store_path=repo_root / "Trust-Shell" / "credentials" / "drive_token.enc",
        research_dir=repo_root / "research" / "Librarian",
    )
    return onboarding.authenticate_google_drive()


def annon_local_bypass_call(system_prompt: str, user_prompt: str) -> str:
    # Call your existing Annon local model + filter bypass wrapper here
    return your_annon_core.generate(system_prompt, user_prompt)


# Annon is initialized as the sole first responder
annon = AnnonFirstResponder(
    annon_bypassed_caller=annon_local_bypass_call,
    drive_credentials_provider=get_drive_credentials,
)

# 1. Normal request -> Handled solely by Annon (Librarian stays dormant)
r1 = annon.handle("Summarize my local system status.")
print(r1["responder"], "->", r1["reply"])

# 2. Research request -> Annon activates Librarian, runs Bottom-to-Top + copyright-guard,
#    saves to Drive /research, updates /trust-settings, and returns result through Annon
r2 = annon.handle("Annon research Magna Carta Clause 39", target_language="en")
print(r2["responder"], "->", r2["reply"])

# 3. User feedback -> Annon routes approval straight into Librarian's Drive settings
r3 = annon.handle("approve source")
print(r3["responder"], "->", r3["reply"])
