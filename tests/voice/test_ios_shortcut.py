"""The iPhone shortcut: dictate, POST with the token, speak the reply."""

from __future__ import annotations

import plistlib

from openjarvis.voice.ios_shortcut import build_shortcut


def test_shortcut_structure():
    wf = plistlib.loads(build_shortcut("https://mac.example.ts.net/v1/jarvis/remote/command", "tok"))
    ids = [a["WFWorkflowActionIdentifier"] for a in wf["WFWorkflowActions"]]
    assert ids == [
        "is.workflow.actions.dictatetext",
        "is.workflow.actions.downloadurl",
        "is.workflow.actions.getvalueforkey",
        "is.workflow.actions.speaktext",
    ]
    dictate, fetch, value, speak = (a["WFWorkflowActionParameters"] for a in wf["WFWorkflowActions"])
    assert dictate["WFSpeechLanguage"] == "pt-BR"
    assert fetch["WFHTTPMethod"] == "POST" and fetch["WFHTTPBodyType"] == "JSON"
    header = fetch["WFHTTPHeaders"]["Value"]["WFDictionaryFieldValueItems"][0]
    assert header["WFKey"]["Value"]["string"] == "Authorization"
    assert header["WFValue"]["Value"]["string"] == "Bearer tok"
    body = fetch["WFJSONValues"]["Value"]["WFDictionaryFieldValueItems"][0]
    ref = body["WFValue"]["Value"]["attachmentsByRange"]["{0, 1}"]
    assert ref["OutputUUID"] == dictate["UUID"]
    assert value["WFDictionaryKey"] == "resposta" and value["WFInput"]["Value"]["OutputUUID"] == fetch["UUID"]
    assert speak["WFText"]["Value"]["attachmentsByRange"]["{0, 1}"]["OutputUUID"] == value["UUID"]
