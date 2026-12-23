"""Regression tests for the snapshot timing benchmark."""

import gzip
import json

from eval import time_load


def test_load_corpus_reads_plain_json(tmp_path, monkeypatch):
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    (corpus_dir / "sample.json").write_text('{"items": [1, 2]}', encoding="utf-8")
    monkeypatch.setattr(time_load, "HERE", tmp_path)

    assert time_load.load_corpus("sample") == {"items": [1, 2]}


def test_load_corpus_reads_gzipped_json(tmp_path, monkeypatch):
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    with gzip.open(corpus_dir / "sample.json.gz", "wt", encoding="utf-8") as stream:
        json.dump({"items": [1, 2]}, stream)
    monkeypatch.setattr(time_load, "HERE", tmp_path)

    assert time_load.load_corpus("sample") == {"items": [1, 2]}


def test_load_questions_maps_home_assistant_task_name(tmp_path, monkeypatch):
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    tasks = [
        {"category": "author", "question": f"Question {i}?", "gold": [f"answer {i}"]}
        for i in range(25)
    ]
    (tasks_dir / "home_assistant_gh.jsonl").write_text(
        "".join(json.dumps(task) + "\n" for task in tasks),
        encoding="utf-8",
    )
    monkeypatch.setattr(time_load, "HERE", tmp_path)

    questions = time_load.load_questions("home_assistant_core")

    assert len(questions) == time_load.QUESTION_COUNT
    assert all(question in {task["question"] for task in tasks} for question in questions)


def test_load_questions_reads_wrapped_json_tasks(tmp_path, monkeypatch):
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    tasks = [
        {"category": "lookup", "question": f"Question {i}?", "gold": [f"answer {i}"]}
        for i in range(25)
    ]
    (tasks_dir / "sample.json").write_text(
        json.dumps({"note": "fixture", "tasks": tasks}),
        encoding="utf-8",
    )
    monkeypatch.setattr(time_load, "HERE", tmp_path)

    assert len(time_load.load_questions("sample")) == time_load.QUESTION_COUNT


def test_load_questions_sample_is_deterministic(tmp_path, monkeypatch):
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    tasks = [
        {"category": "lookup", "question": f"Question {i}?", "gold": [f"answer {i}"]}
        for i in range(25)
    ]
    (tasks_dir / "sample.jsonl").write_text(
        "".join(json.dumps(task) + "\n" for task in tasks),
        encoding="utf-8",
    )
    monkeypatch.setattr(time_load, "HERE", tmp_path)

    assert time_load.load_questions("sample") == time_load.load_questions("sample")
