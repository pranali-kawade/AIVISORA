"""Create the Noise workspace if it does not exist and print its project ID."""
from analysis.noise_case import NOISE_QUESTIONS
from api.main import AuditRequest, ProjectInput, _save_project
from api.projects import list_projects


def main():
    existing = next((project for project in list_projects() if project["name"] == "Noise"), None)
    if existing:
        print(existing["id"])
        return
    project = _save_project(ProjectInput(
        name="Noise",
        audit=AuditRequest(
            target_brand="Noise", category="Budget smartwatches in India",
            website="https://www.gonoise.com/", mode="evidence",
            case_study="noise", prompt_count=len(NOISE_QUESTIONS),
        ),
        prompts=list(NOISE_QUESTIONS),
    ))
    print(project["id"])


if __name__ == "__main__":
    main()
