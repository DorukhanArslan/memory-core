def source_text(value):
    if "activeHistory" not in value:
        return value["file"]["text"]
    options = value["activeHistory"]
    return "START " + options["repeat"] * options["repeatCount"] + " END legacy file bytes.\n"
