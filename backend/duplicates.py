"""Duplicate detection: exact (MD5) + visual (pHash) with optional Ollama AI."""
import asyncio
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional

import imagehash


class DuplicateDetector:
    # pHash Hamming-distance thresholds
    EXACT_THRESHOLD = 0      # identical
    NEAR_THRESHOLD = 10      # very similar (lighting, crop, slight edit)
    GRAY_THRESHOLD = 20      # possibly same scene → send to AI

    def __init__(self, db: Any, ai_checker: Optional[Any] = None):
        self.db = db
        self.ai = ai_checker

    async def detect(self, use_ai: bool = False) -> AsyncGenerator[Dict, None]:
        """
        Run duplicate detection and yield progress events.
        Results are persisted in the duplicate_groups table.
        """
        await self.db.clear_duplicate_groups()

        photos = await self.db.get_all_photos_for_dedup()
        total = len(photos)
        if total == 0:
            yield {"type": "complete", "groups": 0}
            return

        yield {"type": "start", "total": total}

        # ── Phase 1: exact duplicates by content MD5 ─────────────────────────
        yield {"type": "phase", "phase": "md5", "label": "Ricerca duplicati esatti…"}
        md5_map: Dict[str, List[Dict]] = {}
        for p in photos:
            if p["md5"]:
                md5_map.setdefault(p["md5"], []).append(p)

        exact_ids: set[str] = set()
        group_count = 0
        for md5, group in md5_map.items():
            if len(group) < 2:
                continue
            gid = f"md5_{md5}"
            ids = [p["id"] for p in group]
            await self.db.insert_duplicate_group(gid, ids, "md5", 1.0)
            exact_ids.update(ids)
            group_count += 1

        yield {"type": "phase_done", "phase": "md5", "groups": group_count}
        await asyncio.sleep(0)

        # ── Phase 2: visual duplicates by pHash ──────────────────────────────
        yield {"type": "phase", "phase": "phash", "label": "Ricerca duplicati visivi (pHash)…"}
        non_exact = [p for p in photos if p["id"] not in exact_ids and p["phash"]]

        hashes = []
        for p in non_exact:
            try:
                hashes.append((p["id"], imagehash.hex_to_hash(p["phash"]), p))
            except Exception:
                pass

        visited: set[str] = set()
        gray_pairs: List[tuple] = []
        near_group_count = 0

        for i, (id1, h1, _) in enumerate(hashes):
            if id1 in visited:
                continue
            group_ids = [id1]
            for j, (id2, h2, _) in enumerate(hashes):
                if i == j or id2 in visited:
                    continue
                dist = h1 - h2
                if dist <= self.NEAR_THRESHOLD:
                    group_ids.append(id2)
                    visited.add(id2)
                elif use_ai and dist <= self.GRAY_THRESHOLD:
                    gray_pairs.append((id1, id2, dist))

            if len(group_ids) > 1:
                visited.add(id1)
                gid = f"phash_{uuid.uuid4().hex[:12]}"
                # Compute average similarity from the distances (approximate)
                similarity = max(0.0, 1.0 - self.NEAR_THRESHOLD / 64.0)
                await self.db.insert_duplicate_group(gid, group_ids, "phash", round(similarity, 3))
                near_group_count += 1

            if i % 20 == 0:
                await asyncio.sleep(0)

        yield {"type": "phase_done", "phase": "phash", "groups": near_group_count}

        # ── Phase 3 (optional): AI validation of gray-zone pairs ─────────────
        ai_group_count = 0
        if use_ai and gray_pairs and self.ai:
            yield {
                "type": "phase",
                "phase": "ai",
                "label": f"Verifica AI ({len(gray_pairs)} coppie dubbie)…",
            }
            for idx, (id1, id2, dist) in enumerate(gray_pairs):
                p1 = next((p for p in photos if p["id"] == id1), None)
                p2 = next((p for p in photos if p["id"] == id2), None)
                if not p1 or not p2:
                    continue
                try:
                    is_dup = await self.ai.are_duplicates(p1["file_path"], p2["file_path"])
                    if is_dup:
                        similarity = max(0.0, 1.0 - dist / 64.0)
                        gid = f"ai_{uuid.uuid4().hex[:12]}"
                        await self.db.insert_duplicate_group(
                            gid, [id1, id2], "ai", round(similarity, 3)
                        )
                        ai_group_count += 1
                except Exception:
                    pass
                if idx % 5 == 0:
                    yield {
                        "type": "ai_progress",
                        "current": idx + 1,
                        "total": len(gray_pairs),
                    }
                    await asyncio.sleep(0)

            yield {"type": "phase_done", "phase": "ai", "groups": ai_group_count}

        total_groups = group_count + near_group_count + ai_group_count
        yield {"type": "complete", "groups": total_groups}
