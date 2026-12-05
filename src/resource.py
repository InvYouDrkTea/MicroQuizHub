import copy
import json
import logging
import os
import tempfile
import time
from cachetools import cached, TTLCache
from threading import Thread, Lock

cache_maxsize = 8
cache_ttl = 30
archive_interval = 30

quiz_cache = TTLCache(maxsize=cache_maxsize, ttl=cache_ttl)
paper_cache = TTLCache(maxsize=cache_maxsize, ttl=cache_ttl)
group_cache = TTLCache(maxsize=cache_maxsize, ttl=cache_ttl)
result_cache = TTLCache(maxsize=cache_maxsize, ttl=cache_ttl)

_archive_thread_lock = Lock()
_archive_thread = None


class Resource:
    def __init__(self):
        self.answer = []
        self.answer_lock = Lock()
        self.archive_interval = archive_interval
        self._start_archive_thread()

    def _start_archive_thread(self):
        global _archive_thread
        with _archive_thread_lock:
            if _archive_thread is not None and _archive_thread.is_alive():
                return
            _archive_thread = Thread(target=self._archive_loop, daemon=True)
            _archive_thread.start()

    def load_json(self, path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_json(self, path, data):
        dir_name = os.path.dirname(path) or "."
        fd, tmp_path = tempfile.mkstemp(dir=dir_name, prefix=".tmp_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    @cached(quiz_cache)
    def get_quiz(self, quiz_id):
        quiz_dir = []
        for i in os.scandir("quiz"):
            if i.is_dir():
                quiz_dir.append(i.path)
        for i in quiz_dir:
            try:
                quiz = self.load_json(os.path.join(i, "quiz.json"))
                if quiz["id"] == quiz_id:
                    return (i, quiz)
            except (FileNotFoundError, json.decoder.JSONDecodeError, KeyError):
                continue
        return None

    @cached(group_cache)
    def get_group(self, group_id):
        group_dir = os.scandir("group")
        for i in group_dir:
            try:
                group = self.load_json(i.path)
                if group["id"] == group_id:
                    return group
            except (FileNotFoundError, json.decoder.JSONDecodeError, KeyError):
                continue
        return None

    @cached(paper_cache)
    def get_paper(self, paper_id):
        paper_dir = os.scandir("paper")
        for i in paper_dir:
            try:
                paper = self.load_json(i.path)
                if paper["id"] == paper_id:
                    return paper
            except (FileNotFoundError, json.decoder.JSONDecodeError, KeyError):
                continue
        return None

    @cached(result_cache)
    def get_result(self, quiz_id):
        quiz_path = self.get_quiz(quiz_id)
        if quiz_path is None:
            return None
        path = quiz_path[0]
        try:
            data = self.load_json(os.path.join(path, "result.json"))
        except (FileNotFoundError, json.decoder.JSONDecodeError):
            data = None
        return data

    def get_answer(self, quiz_id):
        quiz_path = self.get_quiz(quiz_id)
        if quiz_path is None:
            return None
        path = quiz_path[0]
        try:
            data = self.load_json(os.path.join(path, "answer.json"))
        except (FileNotFoundError, json.decoder.JSONDecodeError):
            data = {"id": quiz_id, "answer": []}
        return data

    def save_answer(self, quiz_id, data):
        quiz_path = self.get_quiz(quiz_id)
        if quiz_path is None:
            return False
        path = quiz_path[0]
        self.save_json(os.path.join(path, "answer.json"), data)
        return True

    def append_answer(self, quiz_id, data):
        quiz_info = self.get_quiz(quiz_id)
        if quiz_info is None:
            return False

        group_id = quiz_info[1].get("group")

        with self.answer_lock:
            answer_sheet = None
            for entry in self.answer:
                if entry.get("id") == quiz_id:
                    answer_sheet = entry
                    break

            if answer_sheet is None:
                answer_sheet = self.get_answer(quiz_id)
                if answer_sheet is None:
                    return False
                self.answer.append(answer_sheet)

            if group_id is None:
                answer_sheet.setdefault("answer", []).append(data)
            else:
                answer_list = answer_sheet.setdefault("answer", [])
                for idx, entry in enumerate(answer_list):
                    if entry.get("token") == data.get("token"):
                        answer_list[idx] = data
                        break
                else:
                    answer_list.append(data)

        return True

    def archive_answer(self):
        with self.answer_lock:
            pending = []
            for idx in range(len(self.answer)):
                quiz_id = self.answer[idx].get("id")
                pending.append((idx, quiz_id, copy.deepcopy(self.answer[idx])))

        for idx, quiz_id, data in pending:
            if quiz_id is None:
                continue
            self.save_answer(quiz_id, data)

    def _archive_loop(self):
        while True:
            time.sleep(self.archive_interval)
            try:
                self.archive_answer()
            except Exception:
                logging.exception("Failed to archive answer cache")