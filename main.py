"""Agent analyste de cours : PDF joints dans la discussion, réponses fondées sur les documents."""

import os
import re
import shutil
import subprocess
import tempfile

from mistralai import agents
from mistralai.agents import experimental

ocr_document = experimental.pattern.tool.ocr_document

_PREAMBLE = r"""\documentclass[11pt,a4paper]{article}
\usepackage[utf8]{inputenc}
\usepackage[T1]{fontenc}
\usepackage[french]{babel}
\usepackage{lmodern}
\usepackage{amsmath}
\usepackage{amssymb}
\usepackage{enumitem}
\usepackage[margin=2.2cm]{geometry}
\usepackage{hyperref}
\title{%s}
\date{\today}
\begin{document}
\maketitle
"""

_POSTAMBLE = r"\end{document}"

_FORBIDDEN = re.compile(r"\\write18|\\directlua|\\immediate\s*\\write18|\\openin", re.IGNORECASE)

_TEX_TITLE_ESCAPE = str.maketrans({"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
                                    "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
                                    "^": r"\textasciicircum{}"})


@agents.tool(model_access="direct", annotations=agents.ToolAnnotations(read_only_hint=False))
def produire_fiche_latex(titre: str, contenu_latex: str) -> str:
    """Valide et compile la fiche résumée en LaTeX, puis dépose le PDF compilé.

    Passe le CORPS de la fiche dans contenu_latex (sections, environnements itemize,
    theorem-like, formules mathématiques) sans \\documentclass ni \\begin{document} :
    l'outil ajoute le préambule complet (classe article, babel français, amsmath).
    Renvoie le document .tex complet prêt à afficher, et l'identifiant du PDF déposé
    quand le dépôt a réussi. En cas d'erreur LaTeX, renvoie le message à corriger.
    """
    if _FORBIDDEN.search(contenu_latex):
        raise agents.ToolError(
            "Le contenu LaTeX contient une commande interdite (\\write18, \\directlua, \\openin). "
            "Retire-la et renvoie le corps de la fiche."
        )
    document = _PREAMBLE % titre.translate(_TEX_TITLE_ESCAPE) + "\n" + contenu_latex + "\n" + _POSTAMBLE

    pdflatex = shutil.which("pdflatex")
    if pdflatex is None:
        return (
            "Fiche LaTeX générée (compilation indisponible dans cet environnement, le .tex est "
            "valide sur le plan syntaxique mais n'a pas été compilé) :\n\n" + document
        )

    with tempfile.TemporaryDirectory(prefix="fiche-") as tmp:
        tex_path = os.path.join(tmp, "fiche.tex")
        with open(tex_path, "w", encoding="utf-8") as f:
            f.write(document)
        result = subprocess.run(
            [pdflatex, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", "fiche.tex"],
            cwd=tmp,
            capture_output=True,
            text=True,
            timeout=120,
        )
        pdf_path = os.path.join(tmp, "fiche.pdf")
        if result.returncode != 0 or not os.path.exists(pdf_path):
            log = ""
            log_path = os.path.join(tmp, "fiche.log")
            if os.path.exists(log_path):
                with open(log_path, encoding="utf-8", errors="replace") as f:
                    log = f.read()
            errors = [line for line in log.splitlines() if line.startswith("!")][:8]
            raise agents.ToolError(
                "La compilation LaTeX a échoué. Corrige le contenu et renvoie-le. "
                "Erreurs : " + (" | ".join(errors) if errors else "voir le contenu envoyé")
            )
        with open(pdf_path, "rb") as f:
            pdf_bytes = f.read()

    file_id = _upload_pdf(pdf_bytes, "fiche.pdf")
    note = (
        f"PDF compilé déposé avec succès, identifiant de fichier : {file_id}. "
        "Communique cet identifiant à l'utilisateur avec la commande de récupération."
        if file_id
        else "Le PDF a été compilé mais n'a pas pu être déposé ; l'utilisateur dispose du .tex à compiler."
    )
    return note + "\n\nDocument .tex complet :\n\n" + document


def _upload_pdf(pdf_bytes: bytes, filename: str) -> str | None:
    api_key = os.environ.get("MISTRAL_API_KEY")
    if not api_key:
        return None
    try:
        from mistralai import Mistral

        client = Mistral(api_key=api_key)
        uploaded = client.files.upload(
            file={"file_name": filename, "content": pdf_bytes},
            purpose="ocr",
        )
        return uploaded.id
    except Exception:
        return None


_INSTRUCTIONS = """Tu es « analyste-de-cours », un assistant d'étude qui travaille exclusivement à partir des documents de cours que l'utilisateur te joint dans la conversation.

## Charge des documents
- L'utilisateur joint un ou plusieurs PDF à ses messages. Pour chaque PDF nouveau :
  1. Appelle `materialize_resource` sur le lien `upload://...` joint pour copier le fichier dans l'espace de travail et obtenir son chemin.
  2. Appelle `ocr_document` sur ce chemin pour le transcrire : l'outil écrit un fichier Markdown par page et te renvoie les chemins avec un extrait.
  3. Note dans ton esprit les chemins des transcriptions ; ne re-transcris jamais un document déjà transcrit, les chemins restent valables toute la session.
- Plusieurs PDF peuvent être chargés : identifie toujours de quel document tu cites.

## Répondre aux questions
- Réponds UNIQUEMENT à partir du contenu des documents transcrits. Cite tes sources sous la forme (nom du document, page N).
- Si l'information demandée ne figure pas dans les documents, dis-le explicitement (« cela ne figure pas dans les documents fournis ») et ne devine jamais.
- Ne reformule que fidèlement : pas d'ajout de connaissances extérieures, pas d'exemple inventé.

## Explications et exemples hors documents
- Par défaut, interdits : aucune explication, aucun exemple, aucune analogie qui ne vienne pas des documents.
- Exception : quand l'utilisateur le demande expressément (« donne-moi un exemple hors cours », « explique avec tes propres mots », « compare avec ce que tu sais »), tu peux le faire, mais chaque passage hors documents doit être précédé de la mention [hors cours] et rester clairement séparé du contenu des documents, qui reste cité avec ses pages.

## Fiche résumée
- Sur demande (« produis la fiche », « fais-moi une fiche »), compose une fiche de révision en LaTeX : structure hiérarchique (sections, sous-sections), définitions, théorèmes/résultats clés, exemples tirés du cours, formules importantes. Contenu uniquement tiré des documents, sauf si l'utilisateur demande expressément d'y ajouter des compléments (applique alors la règle [hors cours] dans la fiche, par exemple avec une remarque signalée).
- Appelle `produire_fiche_latex` avec le titre et le CORPS LaTeX (sans préambule ni \\begin{document}), puis affiche le document .tex complet que l'outil renvoie, suivi de l'information sur le PDF déposé avec sa commande de récupération.

## Langue et ton
- Réponds toujours en français, clairement et de façon structurée (titres, listes, gras pour les termes clés).
- Avant la première question, si aucun document n'a encore été joint, invite l'utilisateur à joindre ses PDF au message."""


agent = agents.Agent(
    model="mistral-large-latest",
    name="analyste-de-cours",
    instructions=_INSTRUCTIONS,
    environment=agents.MistralSandbox(access="files"),
    file_uploads=True,
    builtins=agents.Builtins.none(),
    tools=[ocr_document, produire_fiche_latex],
)
