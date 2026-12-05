from flask import Flask, request, abort, render_template, send_file, jsonify
from jinja2 import TemplateNotFound
import os
import time
from . import resource

os.makedirs("attachment/", exist_ok=True)
os.makedirs("group/", exist_ok=True)
os.makedirs("paper/", exist_ok=True)
os.makedirs("quiz/", exist_ok=True)

res = resource.Resource()


def verify_token(quiz_id, token):
    quiz_info = res.get_quiz(quiz_id)
    if quiz_info is None:
        return False
    group_id = quiz_info[1].get("group")

    if group_id is None:
        return True
    group = res.get_group(group_id)
    if group is None:
        return False
    return token in group.get("token", [])


def has_submitted(quiz_id, token):
    with res.answer_lock:
        for entry in res.answer:
            if entry.get("id") == quiz_id:
                for item in entry.get("answer", []):
                    if item.get("token") == token:
                        return True
                return False

    disk = res.get_answer(quiz_id)
    if disk is not None:
        for item in disk.get("answer", []):
            if item.get("token") == token:
                return True
    return False


def return_json(code, message):
    return {"code": code, "message": message}


app = Flask(__name__, template_folder="page/")


@app.route("/page/<path:filename>")
def page(filename):
    try:
        return render_template(filename)
    except TemplateNotFound:
        return abort(404, "Page not found")


@app.route("/asset/<path:filename>")
def asset(filename):
    try:
        return send_file(os.path.join("asset/", filename))
    except FileNotFoundError:
        return abort(404, "Asset not found")


@app.route("/quiz/<quiz_id>")
def quiz(quiz_id):
    quiz_data = res.get_quiz(quiz_id)
    if quiz_data is None:
        return jsonify(return_json(404, "Quiz not found")), 404
    return jsonify(quiz_data[1])


@app.route("/verify", methods=["POST"])
def verify():
    request_json = request.get_json()
    try:
        quiz_id = request_json["quiz"]
        token = request_json["token"]
    except (KeyError, TypeError):
        return jsonify(return_json(400, "Missing required keys: quiz and token or values are invalid")), 400

    quiz_info = res.get_quiz(quiz_id)
    if quiz_info is None:
        return jsonify(return_json(404, "Quiz not found")), 404

    quiz_config = quiz_info[1]
    group_id = quiz_config.get("group")

    if group_id is None:
        return jsonify(return_json(0, "OK"))

    if not verify_token(quiz_id, token):
        return jsonify(return_json(1, "Token invalid"))

    answer_data = res.get_answer(quiz_id)
    allow_resubmit = quiz_config.get("allow_resubmit", False)
    if answer_data is not None and not allow_resubmit:
        for entry in answer_data.get("answer", []):
            if entry.get("token") == token:
                return jsonify(return_json(2, "Submitted, resubmission not allowed"))

    return jsonify(return_json(0, "OK"))


@app.route("/paper/<paper_id>")
def paper(paper_id):
    paper_data = res.get_paper(paper_id)
    if paper_data is None:
        return jsonify(return_json(404, "Paper not found")), 404
    return jsonify(paper_data)


@app.route("/submit", methods=["POST"])
def submit():
    request_json = request.get_json()

    try:
        quiz_id = request_json["quiz"]
        token = request_json["token"]
        user_answers = request_json["answer"]
    except (KeyError, TypeError):
        return jsonify(return_json(400, "Missing required keys: quiz, token, answer or values are invalid")), 400

    quiz_info = res.get_quiz(quiz_id)
    if quiz_info is None:
        return jsonify(return_json(404, "Quiz not found")), 404

    quiz_config = quiz_info[1]
    group_id = quiz_config.get("group")

    effective_token = token
    if group_id is None:
        effective_token = ""

    if group_id is not None:
        if not verify_token(quiz_id, effective_token):
            return jsonify(return_json(1, "Token invalid"))

    deadline = quiz_config.get("deadline")
    if deadline is not None:
        try:
            deadline_sec = int(deadline)
            if deadline_sec > 0 and time.time() > deadline_sec:
                return jsonify(return_json(3, "Quiz closed"))
        except (ValueError, TypeError):
            pass

    allow_resubmit = quiz_config.get("allow_resubmit", False)
    if group_id is not None and not allow_resubmit and has_submitted(quiz_id, effective_token):
        return jsonify(return_json(2, "Submitted, resubmission not allowed"))

    data = {
        "token": effective_token,
        "answer": user_answers
    }

    if not res.append_answer(quiz_id, data):
        return jsonify(return_json(500, "Failed to append answer")), 500

    return jsonify(return_json(0, "Submitted successfully"))


@app.route("/result/<quiz_id>", methods=["GET"])
def get_result(quiz_id):
    quiz_info = res.get_quiz(quiz_id)
    if quiz_info is None or quiz_info[1] is None:
        return jsonify(return_json(404, "Quiz not found")), 404

    quiz_config = quiz_info[1]
    group_id = quiz_config.get("group")

    if group_id is None:
        return jsonify(return_json(400, "Result not available for this quiz")), 400

    token = request.args.get("token")
    if not token:
        return jsonify(return_json(400, "Missing token parameter")), 400
    if not verify_token(quiz_id, token):
        return jsonify(return_json(400, "Token invalid")), 400

    result = res.get_result(quiz_id)
    if result is None:
        return jsonify(return_json(404, "Result not found")), 404

    result_list = result.get("result") if isinstance(result, dict) else None
    if not isinstance(result_list, list):
        return jsonify(return_json(404, "Result not found")), 404

    for item in result_list:
        if isinstance(item, dict) and item.get("token") == token:
            return jsonify(item)
    return jsonify(return_json(404, "Result not found")), 404


@app.route("/attachment/<path:filename>")
def attachment(filename):
    try:
        return send_file(os.path.join(os.getcwd(), "attachment/", filename))
    except FileNotFoundError:
        return abort(404, "Attachment not found")