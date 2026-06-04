"""Ollama-based AI visual similarity checker (uses LLaVA)."""
import base64
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_PROMPT = (
    "Guarda queste due immagini. Sono la stessa foto o rappresentano la stessa "
    "scena (magari con leggere differenze di ritaglio, luminosità o compressione)? "
    "Rispondi SOLO con 'SI' o 'NO'."
)


class AIChecker:
    """
    Wrapper around the Ollama Python client for pairwise image comparison.
    Falls back gracefully if ollama is unavailable.
    """

    def __init__(self, model: str = "llava"):
        self.model = model
        self._client: Optional[object] = None
        self._available: Optional[bool] = None

    async def _get_client(self):
        if self._available is False:
            return None
        if self._client is None:
            try:
                import ollama  # type: ignore

                # Quick connectivity test
                ollama.list()
                self._client = ollama
                self._available = True
            except Exception as exc:
                logger.warning("Ollama non disponibile: %s", exc)
                self._available = False
                return None
        return self._client

    async def is_available(self) -> bool:
        client = await self._get_client()
        return client is not None

    async def are_duplicates(self, path1: str, path2: str) -> bool:
        """Return True if the AI considers the two images the same photo."""
        client = await self._get_client()
        if client is None:
            return False
        try:
            img1_b64 = _encode_image(path1)
            img2_b64 = _encode_image(path2)
            if img1_b64 is None or img2_b64 is None:
                return False

            response = client.chat(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": _PROMPT,
                        "images": [img1_b64, img2_b64],
                    }
                ],
            )
            answer: str = response["message"]["content"].strip().upper()
            return answer.startswith("SI") or answer.startswith("SÌ")
        except Exception as exc:
            logger.warning("Errore AI checker: %s", exc)
            return False

    async def describe_photo(self, path: str) -> Optional[str]:
        """Return a short Italian description of the photo content."""
        client = await self._get_client()
        if client is None:
            return None
        try:
            img_b64 = _encode_image(path)
            if img_b64 is None:
                return None
            response = client.chat(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            "Descrivi brevemente (1-2 frasi) cosa mostra questa foto. "
                            "Rispondi in italiano."
                        ),
                        "images": [img_b64],
                    }
                ],
            )
            return response["message"]["content"].strip()
        except Exception as exc:
            logger.warning("Errore descrizione AI: %s", exc)
            return None

    async def matches_query(self, image_path: str, query: str) -> bool:
        """Return True if the AI thinks this image matches the given text description."""
        client = await self._get_client()
        if client is None:
            return False
        try:
            img_b64 = _encode_image(image_path)
            if img_b64 is None:
                return False
            response = client.chat(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            f'Questa immagine corrisponde alla descrizione: "{query}"? '
                            "Rispondi SOLO con 'SI' oppure 'NO'."
                        ),
                        "images": [img_b64],
                    }
                ],
            )
            answer: str = response["message"]["content"].strip().upper()
            return answer.startswith("SI") or answer.startswith("SÌ")
        except Exception as exc:
            logger.warning("Errore AI matches_query: %s", exc)
            return False

    async def suggest_category(self, path: str, categories: list[str]) -> Optional[str]:
        """Ask the AI to pick the most fitting category from the provided list."""
        client = await self._get_client()
        if client is None:
            return None
        if not categories:
            return None
        try:
            img_b64 = _encode_image(path)
            if img_b64 is None:
                return None
            cat_list = ", ".join(categories)
            response = client.chat(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            f"Guarda questa foto. Quale di queste categorie si adatta meglio? "
                            f"Categorie: {cat_list}. "
                            "Rispondi SOLO con il nome esatto della categoria, senza altro testo."
                        ),
                        "images": [img_b64],
                    }
                ],
            )
            answer = response["message"]["content"].strip()
            # Validate the answer is one of the provided categories
            for cat in categories:
                if cat.lower() == answer.lower():
                    return cat
            return None
        except Exception as exc:
            logger.warning("Errore AI categorizzazione: %s", exc)
            return None


def _encode_image(path: str, max_bytes: int = 3 * 1024 * 1024) -> Optional[str]:
    """Read an image file and return its base64 encoding, resizing if needed."""
    try:
        from PIL import Image
        import io

        p = Path(path)
        if not p.exists():
            return None

        # Resize large images to keep the prompt within Ollama limits
        with Image.open(str(p)) as img:
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=75)
            data = buf.getvalue()

        return base64.b64encode(data).decode()
    except Exception:
        return None
