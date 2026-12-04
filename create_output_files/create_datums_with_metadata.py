"""Create small text output files, each with random metadata.

Used to fill a project with many datums from many executions (run as a task, one execution per `batch`).
Each file contains a paragraph of fake text; its metadata is a random JSON object whose size averages
`metadata_bytes`.
"""

import json
import random
from pathlib import Path

import valohai
from faker import Faker

default_parameters = {"batch": 0, "nr_of_files": 2, "metadata_bytes": 500}

valohai.prepare(
    step="create-datums-with-metadata",
    image="ghcr.io/astral-sh/uv:python3.13-bookworm-slim",
    default_parameters=default_parameters,
)

output_dir = "datums"

# keys repeat across datums, as they do in real metadata
METADATA_KEYS = [
    "author",
    "category",
    "checksum_note",
    "comment",
    "dataset",
    "description",
    "epoch",
    "experiment",
    "feature_count",
    "label",
    "language",
    "learning_rate",
    "model",
    "notes",
    "origin",
    "owner",
    "quality",
    "region",
    "sample_count",
    "score",
    "source",
    "split",
    "stats",
    "status",
    "tags",
    "team",
    "threshold",
    "title",
    "version",
    "weight",
]

fake = Faker()


def random_value():
    """Return a random metadata value: text, a number, a list of words or a small nested object."""
    kind = random.choice(("word", "sentence", "int", "float", "words", "object"))
    if kind == "word":
        return fake.word()
    if kind == "sentence":
        return fake.sentence()
    if kind == "int":
        return random.randint(0, 100_000)
    if kind == "float":
        return round(random.random(), 5)
    if kind == "words":
        return fake.words(nb=random.randint(2, 5))
    return {name: round(random.random(), 4) for name in ("mean", "std", "min", "max")}


def random_metadata(batch: int, index: int, target_bytes: int) -> dict:
    """Build random metadata of roughly `target_bytes` bytes as JSON."""
    metadata: dict = {"batch": batch, "index": index}
    keys = random.sample(METADATA_KEYS, len(METADATA_KEYS))
    while keys and len(json.dumps(metadata)) < target_bytes:
        metadata[keys.pop()] = random_value()
    return metadata


batch = valohai.parameters("batch").value
nr_of_files = valohai.parameters("nr_of_files").value
metadata_bytes = valohai.parameters("metadata_bytes").value
output_path = valohai.outputs(output_dir)

sizes = []
with valohai.output_properties() as properties:
    for index in range(nr_of_files):
        file_name = f"batch-{batch}-{index}.txt"
        Path(output_path.path(file_name)).write_text(fake.paragraph(nb_sentences=5) + "\n")

        # target drawn from 50-150 % of metadata_bytes, so the average is about metadata_bytes
        target = random.randint(metadata_bytes // 2, metadata_bytes * 3 // 2)
        metadata = random_metadata(batch, index, target)
        properties.add(file=Path(output_dir) / file_name, properties=metadata)

        size = len(json.dumps(metadata))
        sizes.append(size)
        print(f"Created {file_name} with {size} bytes of metadata")

if sizes:
    print(f"Created {len(sizes)} files, average metadata size {sum(sizes) / len(sizes):.0f} bytes")
