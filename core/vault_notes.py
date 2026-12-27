"""Markdown supplied only by explicit memory workspace initialization."""
import json

WORKSPACE = "OMEGA Memory"
FOLDERS = (
    "00 Inbox", "01 Personal", "02 Conversations", "03 Daily Journal",
    "04 Projects", "05 Knowledge", "06 Research", "07 Tasks", "08 Experiences",
    "09 Skills", "10 Summaries", "11 Ideas", "12 Decisions", "Templates", "Archive",
)

_DASHBOARD = """## Personal
[[OMEGA Memory/01 Personal/Profile|Profile]] · [[OMEGA Memory/01 Personal/Preferences|Preferences]] · [[OMEGA Memory/01 Personal/Goals|Goals]]

## Active projects
- [[OMEGA Memory/04 Projects/OMEGA|OMEGA]] — local personal assistant
- [[OMEGA Memory/04 Projects/ARIA|ARIA]] — software engineering harness

## Work and learning

- **Tasks** · 07 Tasks · [[OMEGA Memory/Templates/Task|Task]]
- **Research** · 06 Research · [[OMEGA Memory/Templates/Research|Research]]
- **Knowledge** · 05 Knowledge · [[OMEGA Memory/Templates/Knowledge Note|Knowledge note]]
- **Daily journal** · 03 Daily Journal · [[OMEGA Memory/Templates/Daily Journal|Daily journal]]
- **Decisions** · 12 Decisions · [[OMEGA Memory/Templates/Decision|Decision]]
- **Experiences** · 08 Experiences · [[OMEGA Memory/Templates/Experience|Experience]]
- **Conversations** · 02 Conversations · [[OMEGA Memory/Templates/Conversation Summary|Conversation summary]]
- **Projects** · 04 Projects · [[OMEGA Memory/Templates/Project|Project]]

## Organizing memory

Capture notes in **00 Inbox**. Copy a template into the matching folder, rename it and link it to a project. Date journal entries with YYYY-MM-DD. Keep verified facts separate from open questions and cite sources for research.

Use **09 Skills** for practice records, **10 Summaries** for periodic reviews and **11 Ideas** for proposals. Move inactive notes to **Archive** when you choose. OMEGA searches this workspace only on request. Keep credentials out of notes.
"""

_TEMPLATES = {
    "Daily Journal": ("Date", "Focus", "What happened", "What to carry forward"),
    "Project": ("Purpose", "Requirements", "Milestones", "Acceptance checks", "Next action"),
    "Research": ("Question", "Sources and dates", "Findings", "Uncertainties"),
    "Decision": ("Date and context", "Options", "Choice and rationale", "When to revisit"),
    "Experience": ("Situation", "Action", "Outcome", "Lesson"),
    "Conversation Summary": ("Date and topic", "Confirmed facts", "Decisions", "Open questions", "Follow-up"),
    "Task": ("Objective", "Due date", "Steps", "Definition of done"),
    "Knowledge Note": ("Concept", "Explanation", "Evidence and sources", "Related notes"),
}


def initial_notes(user_name=""):
    notes = {}

    def add(path, title, tag, body):
        notes[path + ".md"] = (
            f"---\ntitle: {json.dumps(title)}\ntags: [omega, {tag}]\n---\n\n"
            f"# {title}\n\n{body.rstrip()}\n"
        )

    add("OMEGA Dashboard", "OMEGA Dashboard", "dashboard", _DASHBOARD)
    profile = "## Preferred name"
    if user_name:
        profile += "\n\n" + user_name
    add("01 Personal/Profile", "Profile", "personal", profile)
    add("01 Personal/Preferences", "Preferences", "personal", "## Confirmed preferences")
    add("01 Personal/Goals", "Goals", "personal", "## Goals\n\n## Milestones")
    add("04 Projects/OMEGA", "OMEGA", "project",
        "A local-first personal AI assistant designed for limited hardware, "
        "with Hermes 3 as its current primary model.")
    add("04 Projects/ARIA", "ARIA", "project",
        "A model-independent agentic software engineering harness inspired by modern coding assistants.")
    for name, sections in _TEMPLATES.items():
        body = "\n\n".join(f"## {section}" for section in sections)
        add("Templates/" + name, name, "template", body)
    return notes
