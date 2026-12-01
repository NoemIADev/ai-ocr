from pathlib import Path


PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"

# TODO: valider les noms de prompt autorisés, mettre les prompts en cache et
# remplacer l'extension accidentelle .yxy par une extension explicite.

def load_prompt(name: str) -> str:
    for suffix in (".txt", ".TXT", ".md", ".yxy"):
        prompt_path = PROMPTS_DIR / f"{name}{suffix}"
        if prompt_path.exists():
            return prompt_path.read_text(encoding="utf-8")

    raise FileNotFoundError(f"Prompt introuvable: {name}")
