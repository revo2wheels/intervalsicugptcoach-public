class AuditHalt(Exception):
    """
    Raised when audit chain must halt due to integrity or data issues.

    Supports:
    - hard  → real error
    - soft  → data issue, shown as "not enough data" with the halt message
    - info  → graceful early return, shown the same way
    """

    # Extra answer fields a halt may carry (NO_TRAINING_LOAD: report_built, period, reason,
    # what_you_can_do, note_for_assistant, placed in the mock's order; FULL_DATA_UNAVAILABLE:
    # last_activity_date). A halt without details answers exactly as before.
    DETAIL_ORDER_BEFORE_MESSAGE = ("period", "reason")
    DETAIL_ORDER_AFTER_MESSAGE = ("what_you_can_do", "note_for_assistant")

    def __init__(self, message, code="DATA_INTEGRITY", severity="soft", details=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.severity = severity
        self.details = dict(details or {})

    def to_dict(self):
        if self.severity in ("info", "soft"):
            return self.to_ok_dict()

        return {
            "status": "halted",
            "error_type": self.code,
            "severity": self.severity,
            "message": self._friendly_message()
        }

    def to_ok_dict(self, report_type=None):
        """ used for info and soft halts: the app shows message on its insufficient_data card"""
        message = self._friendly_message()
        if "report_built" in self.details:
            # The "weekly report not built" answer (NO_TRAINING_LOAD), in the mock's order
            return self._ok_dict_with_details(message, report_type)
        return {
            "status": "ok",
            "error_type": self.code,
            "severity": self.severity,
            "message": message,
            "report_type": report_type,
            # Any other halt's facts (FULL_DATA_UNAVAILABLE: last_activity_date) follow
            # report_type, so no field of the plain answer moves; none for a halt without details
            **self.details,
            "output_format": "semantic_json",
            "semantic_graph": {
                "meta": {
                    "note": "insufficient_data",
                    "message": message
                }
            },
            "compliance": {},
            "logs": ""
        }

    def _ok_dict_with_details(self, message, report_type):
        """to_ok_dict's answer with the halt's details; every field of the plain answer is kept."""
        d = self.details
        out = {"status": "ok"}
        if "report_built" in d:
            out["report_built"] = d["report_built"]
        out["error_type"] = self.code
        out["severity"] = self.severity
        out["report_type"] = report_type
        for key in self.DETAIL_ORDER_BEFORE_MESSAGE:
            if key in d:
                out[key] = d[key]
        out["message"] = message
        for key in self.DETAIL_ORDER_AFTER_MESSAGE:
            if key in d:
                out[key] = d[key]
        out["output_format"] = "semantic_json"
        out["semantic_graph"] = {
            "meta": {
                "note": "insufficient_data",
                "message": message
            }
        }
        out["compliance"] = {}
        out["logs"] = ""
        return out

    def _friendly_message(self):
        if "snapshot source empty" in self.message.lower():
            return "No training data available for the selected period."
        if "missing 'type' column" in self.message.lower():
            return "Training data schema incomplete. Please re-sync activities."
        return self.message
