"""Model-based test of the folder-mode index (#84): hypothesis runs random sequences of the three writers of a
live gallery (a photo upserted, the bake finishing, a final caption chosen) against a small model of what each
should do, and after every step checks ``index.json``, ``status.json`` and the files beside them against it.

Example tests cover the known paths one by one; this checks that no order of them breaks the rules:
- a caption choice is refused while photos are still queued, and a refused choice changes nothing
- a photo id is listed at most once, in the order the photos last arrived
- a photo's XMP sidecar always carries its ``final_caption``
- every rendition a listed photo names is on disk, and finishing removes exactly the ones nothing lists

The steps run one after another in one process. Two processes writing at once are not modelled here.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import shutil
import tempfile
from pathlib import Path

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from PIL import Image
from test_properties import OPTIONS, xml_text, xmp_description

from lightbox_bake.fixture import fixture_records
from lightbox_bake.index import CaptionChoiceError, choose_final_caption, finish_gallery, upsert_photo
from lightbox_bake.sources import SourceRecord


def _jpeg(color: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), color).save(buf, "JPEG")
    return buf.getvalue()


IMAGES = [_jpeg(color) for color in ("#aa3311", "#11aa33", "#3311aa")]
NOT_AN_IMAGE = b"not an image"
SHA = [hashlib.sha256(raw).hexdigest() for raw in IMAGES]
PHOTO_IDS = [sha[:16] for sha in SHA]
CAPTIONS = [record.caption for record in fixture_records()][:4]

images = st.integers(0, len(IMAGES) - 1)
captions = st.integers(0, len(CAPTIONS) - 1)
queues = st.integers(-1, 3)


class FolderIndex(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.out = Path(tempfile.mkdtemp(prefix="index-model-"))
        self.photos: dict[str, dict] = {}  # id -> caption, in index order
        self.queue = 0
        self.written = False

    def teardown(self) -> None:
        shutil.rmtree(self.out, ignore_errors=True)

    # ── the model's side of an upsert ──

    def _upsert(self, record: SourceRecord, queue: int, *, adds: str | None, drops: str | None) -> None:
        reason = upsert_photo(self.out, record, source="folder", queue=queue)
        if drops is not None:
            self.photos.pop(drops, None)
        if adds is None:
            assert reason  # a skip says why
        else:
            assert reason is None
            self.photos.pop(adds, None)  # a photo that arrives again moves to the end
            self.photos[adds] = copy.deepcopy(record.caption)
        self.queue = max(queue, 0)
        self.written = True

    @staticmethod
    def _record(raw: bytes | None, caption: int, sha256: str | None) -> SourceRecord:
        return SourceRecord(
            uri="photo.jpg", caption=copy.deepcopy(CAPTIONS[caption]), load_bytes=lambda: raw, sha256=sha256
        )

    # ── rules ──

    @rule(image=images, caption=captions, queue=queues, declared=st.sampled_from(["lower", "upper", "none"]))
    def photo_arrives(self, image: int, caption: int, queue: int, declared: str) -> None:
        sha = {"lower": SHA[image], "upper": SHA[image].upper(), "none": None}[declared]
        self._upsert(self._record(IMAGES[image], caption, sha), queue, adds=PHOTO_IDS[image], drops=None)

    @rule(image=images, caption=captions, queue=queues)
    def photo_can_no_longer_be_read(self, image: int, caption: int, queue: int) -> None:
        # The record still declares its hash, so its old entry goes.
        self._upsert(self._record(None, caption, SHA[image]), queue, adds=None, drops=PHOTO_IDS[image])

    @rule(caption=captions, queue=queues)
    def unreadable_record_without_a_hash_changes_no_photo(self, caption: int, queue: int) -> None:
        self._upsert(self._record(None, caption, None), queue, adds=None, drops=None)

    @rule(image=images, other=images, caption=captions, queue=queues)
    def bytes_do_not_match_the_declared_hash(self, image: int, other: int, caption: int, queue: int) -> None:
        if image == other:
            return
        self._upsert(self._record(IMAGES[image], caption, SHA[other]), queue, adds=None, drops=PHOTO_IDS[other])

    @rule(caption=captions, queue=queues, declared=st.booleans())
    def bytes_are_not_an_image(self, caption: int, queue: int, declared: bool) -> None:
        sha = hashlib.sha256(NOT_AN_IMAGE).hexdigest() if declared else None
        self._upsert(self._record(NOT_AN_IMAGE, caption, sha), queue, adds=None, drops=None)

    @rule()
    def bake_finishes(self) -> None:
        finish_gallery(self.out, source="folder")
        self.queue = 0
        self.written = True
        # Pruning leaves exactly the files the index names.
        on_disk = {
            path.relative_to(self.out).as_posix()
            for sub in ("images", "thumbs", "xmp")
            for path in (self.out / sub).rglob("*")
            if path.is_file()
        }
        assert on_disk == {name for photo in self._index()["photos"] for name in self._files(photo)}

    @rule(
        ids=st.lists(st.sampled_from([*PHOTO_IDS, "deadbeefdeadbeef"]), max_size=4),
        option=st.sampled_from(OPTIONS),
    )
    def caption_is_chosen(self, ids: list[str], option: str) -> None:
        refusal = 400 if not ids else 404 if not self.written else 409 if self.queue > 0 else None
        if refusal is not None:
            before = self._snapshot()
            with pytest.raises(CaptionChoiceError) as raised:
                choose_final_caption(self.out, ids, option)
            assert raised.value.status == refusal
            assert self._snapshot() == before  # a refused choice changes nothing
            return
        result = choose_final_caption(self.out, ids, option)
        updated = []
        for photo_id in dict.fromkeys(ids):
            caption = self.photos.get(photo_id)
            text = (caption or {}).get("caption_variants", {}).get(option, "")
            if caption is None or not text.strip():
                continue
            profile = {**(caption.get("profile") or {}), "target_category": option}
            self.photos[photo_id] = {**caption, "final_caption": text, "selected_category": option, "profile": profile}
            updated.append(photo_id)
        assert result["updated"] == updated
        assert [entry["id"] for entry in result["skipped"]] == [i for i in dict.fromkeys(ids) if i not in updated]

    # ── reading the gallery back ──

    def _index(self) -> dict:
        return json.loads((self.out / "index.json").read_text(encoding="utf-8"))

    @staticmethod
    def _files(photo: dict) -> set[str]:
        return {photo["image"], photo["thumb"], photo["xmp"], *(entry["src"] for entry in photo["thumbs"])}

    def _snapshot(self) -> dict[str, bytes]:
        return {
            path.relative_to(self.out).as_posix(): path.read_bytes()
            for path in self.out.rglob("*")
            if path.is_file() and path.name != ".index.lock"
        }

    @invariant()
    def index_matches_the_model(self) -> None:
        if not self.written:
            assert not (self.out / "index.json").exists()
            return
        index = self._index()
        assert [photo["id"] for photo in index["photos"]] == list(self.photos)  # each id once, in arrival order
        assert index["queue"] == self.queue
        assert [photo["caption"] for photo in index["photos"]] == list(self.photos.values())
        status = json.loads((self.out / "status.json").read_text(encoding="utf-8"))
        assert (status["queue"], status["count"]) == (self.queue, len(self.photos))

    @invariant()
    def listed_photos_have_their_files_and_their_caption_in_the_sidecar(self) -> None:
        if not self.written:
            return
        for photo in self._index()["photos"]:
            for name in self._files(photo):
                assert (self.out / name).is_file(), name
            assert xmp_description(self.out / photo["xmp"]) == xml_text(photo["caption"]["final_caption"])


def test_no_order_of_upserts_finishes_and_choices_breaks_the_folder_index() -> None:
    # Each step renders images, so a run is a quarter of the profile's examples (750 under the deep profile).
    examples = max(settings().max_examples // 4, 20)
    run_state_machine_as_test(FolderIndex, settings=settings(max_examples=examples, stateful_step_count=20))
