"""Build the iPhone Siri Shortcut "Jarvis" that talks to this Mac.

The shortcut dictates what the user says (pt-BR), POSTs it to the remote
command route with the token, reads ``resposta`` from the JSON reply and
speaks it. ``jarvis remote shortcut`` writes it, signs it with macOS
``shortcuts sign`` and saves it to iCloud Drive, where the iPhone opens it.
"""

from __future__ import annotations

import plistlib
import uuid
from typing import Any, Dict, List

OBJ = "￼"  # the placeholder character a variable occupies in a text field


def _text(value: str) -> Dict[str, Any]:
    return {"Value": {"string": value, "attachmentsByRange": {}}, "WFSerializationType": "WFTextTokenString"}


def _var_text(output_name: str, output_uuid: str) -> Dict[str, Any]:
    return {
        "Value": {
            "string": OBJ,
            "attachmentsByRange": {
                "{0, 1}": {"OutputName": output_name, "OutputUUID": output_uuid, "Type": "ActionOutput"}
            },
        },
        "WFSerializationType": "WFTextTokenString",
    }


def _var(output_name: str, output_uuid: str) -> Dict[str, Any]:
    return {
        "Value": {"OutputName": output_name, "OutputUUID": output_uuid, "Type": "ActionOutput"},
        "WFSerializationType": "WFTextTokenAttachment",
    }


def _dict(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"Value": {"WFDictionaryFieldValueItems": items}, "WFSerializationType": "WFDictionaryFieldValue"}


def _item(key: str, value: Dict[str, Any], item_type: int = 0) -> Dict[str, Any]:
    return {"WFItemType": item_type, "WFKey": _text(key), "WFValue": value}


def build_shortcut(url: str, token: str, *, speak_on_mac: bool = False) -> bytes:
    """The shortcut as a (unsigned) binary property list."""
    dictated, fetched, value = (str(uuid.uuid4()).upper() for _ in range(3))
    body = [_item("texto", _var_text("Dictated Text", dictated))]
    if speak_on_mac:
        body.append(
            _item("falar_no_mac", {"Value": True, "WFSerializationType": "WFNumberSubstitutableState"}, item_type=4)
        )
    actions = [
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.dictatetext",
            "WFWorkflowActionParameters": {
                "UUID": dictated,
                "WFSpeechLanguage": "pt-BR",
                "WFDictateTextStopListening": "After Pause",
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.downloadurl",
            "WFWorkflowActionParameters": {
                "UUID": fetched,
                "WFURL": url,
                "WFHTTPMethod": "POST",
                "ShowHeaders": True,
                "WFHTTPHeaders": _dict([_item("Authorization", _text(f"Bearer {token}"))]),
                "WFHTTPBodyType": "JSON",
                "WFJSONValues": _dict(body),
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.getvalueforkey",
            "WFWorkflowActionParameters": {
                "UUID": value,
                "WFInput": _var("Contents of URL", fetched),
                "WFDictionaryKey": "resposta",
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.speaktext",
            "WFWorkflowActionParameters": {
                "UUID": str(uuid.uuid4()).upper(),
                "WFText": _var_text("Dictionary Value", value),
            },
        },
    ]
    workflow = {
        "WFWorkflowActions": actions,
        "WFWorkflowClientVersion": "2302.0.4",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 255, "WFWorkflowIconGlyphNumber": 59511},
        "WFWorkflowImportQuestions": [],
        "WFWorkflowInputContentItemClasses": ["WFStringContentItem"],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": [],
        "WFWorkflowHasShortcutInputVariables": False,
    }
    return plistlib.dumps(workflow, fmt=plistlib.FMT_BINARY)


__all__ = ["build_shortcut"]
