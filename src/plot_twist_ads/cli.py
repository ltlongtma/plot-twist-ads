from pathlib import Path

import click
import typer

from . import analyze, build, doctor, env, source
from .dub import mix
from .render import composite
from .project import write_skeleton
from .errors import PtaError


class _PtaGroup(typer.core.TyperGroup):
    """Print PtaError as `error: <message>` and exit 2."""

    def invoke(self, ctx: click.Context):
        try:
            return super().invoke(ctx)
        except PtaError as e:
            typer.echo(f"error: {e}", err=True)
            raise typer.Exit(2) from e


app = typer.Typer(cls=_PtaGroup, add_completion=False, no_args_is_help=True, help="Plot-twist promo video builder.")


@app.callback()
def main(
    ctx: typer.Context,
    project: Path = typer.Option(Path.cwd, "--project", "-p", help="Project directory.", show_default="cwd"),
) -> None:
    ctx.obj = {"project": project.resolve()}


@app.command("doctor")
def doctor_cmd(
    install_tts: bool = typer.Option(False, "--install-tts", help="Create the isolated voice-cloning venv first."),
) -> None:
    """Check ffmpeg, Chrome, device, stems and TTS."""
    if install_tts:
        env.install_tts()
    failed = False
    for c in doctor.run_checks():
        mark = "✓" if c.ok else "✗"
        line = f"{mark} {c.name}: {c.detail}" + (f" — {c.hint}" if c.hint else "")
        if not c.ok and c.name not in doctor.REQUIRED:
            line += " [optional]"
        typer.echo(line)
        failed |= not c.ok and c.name in doctor.REQUIRED
    if failed:
        raise typer.Exit(1)


@app.command("init")
def init_cmd(directory: Path = typer.Argument(..., metavar="DIR", help="Project directory to create or fill.")) -> None:
    """Write a commented project.yaml skeleton into DIR."""
    typer.echo(f"wrote {write_skeleton(directory)}")


@app.command("search")
def search_cmd(
    need: str = typer.Argument(..., help="What the clip should show, e.g. 'detective asks who did it'."),
    n: int = typer.Option(5, "-n", help="Number of candidates."),
) -> None:
    """Print a JSON array of source clip candidates (Creative Commons first)."""
    typer.echo(source.candidates_json(source.search(need, n)))


@app.command("fetch")
def fetch_cmd(
    ctx: typer.Context,
    target: str = typer.Argument(..., metavar="URL|FILE", help="Video URL or local file."),
    i_have_rights: bool = typer.Option(
        False, "--i-have-rights", help="Confirm the user may use this clip (required unless Creative Commons)."
    ),
) -> None:
    """Fetch the source clip into source/ and record it in project.yaml."""
    typer.echo(f"fetched {source.fetch(ctx.obj['project'], target, i_have_rights)}")


@app.command("analyze")
def analyze_cmd(ctx: typer.Context) -> None:
    """Transcribe the source range, detect the movie box and cuts, write work/analysis.json and work/contact.jpg."""
    typer.echo(f"wrote {analyze.analyze(ctx.obj['project'])}")


@app.command("dub")
def dub_cmd(ctx: typer.Context) -> None:
    """Separate vocals, generate voice-cloned takes, place and mix; write work/mix.wav and work/dub/choices.json."""
    out, choices = mix.dub(ctx.obj["project"])
    for i, c in choices.items():
        flags = (f" OVERFLOW {c.overflow_s:.2f}s" if c.overflow_s > 0 else "") + (" MISHEARD" if c.misheard else "")
        typer.echo(f"cue {i}: start {c.start:.2f}s x{c.tempo:.2f} match {c.take.match:.2f}{flags} | {c.take.heard}")
    typer.echo(f"wrote {out}")


@app.command("render")
def render_cmd(
    ctx: typer.Context,
    mix_file: Path | None = typer.Option(
        None, "--mix", help="Audio to use instead of the source audio, e.g. work/mix.wav (relative paths are inside the project)."
    ),
) -> None:
    """Render out/video.mp4: movie band, hook, product scenes and subtitles."""
    project = ctx.obj["project"]
    typer.echo(f"wrote {composite.render(project, None if mix_file is None else project / mix_file)}")


@app.command("build")
def build_cmd(ctx: typer.Context) -> None:
    """Dub (when possible), render, and write out/video.mp4, out/report.json and out/qa.jpg."""
    typer.echo(f"wrote {build.build(ctx.obj['project'])}")
