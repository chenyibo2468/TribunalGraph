"""FastAPI entry point for TribunalGraph."""

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from ..config import ROOT, Settings
from .runner import MAX_UPLOAD_BYTES, TribunalRunManager, TribunalStreamRequest


class _TribunalStream(StreamingResponse):
    async def stream_response(self, send):
        try:
            await super().stream_response(send)
        finally:
            # A disconnect can also interrupt send(), outside the iterator.
            await self.body_iterator.aclose()


def create_app(settings=None, corpus_dir=None, history_path=None, runtime_factory=None,
               demo_step_delay=0.12) -> FastAPI:
    app = FastAPI(title="TribunalGraph")
    manager = TribunalRunManager(
        settings or Settings(), corpus_dir or ROOT / "data" / "corpus",
        history_path or ROOT / "data" / "run_history.json", runtime_factory, demo_step_delay,
    )
    app.state.manager = manager

    @app.get("/api/health")
    def health():
        return manager.health_info()

    @app.get("/api/corpus")
    def corpus():
        return manager.list_corpus()

    @app.post("/api/corpus/upload")
    def upload(file: UploadFile):
        try:
            return manager.save_upload(file.filename or "", file.file.read(MAX_UPLOAD_BYTES + 1))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/tribunal/stream")
    async def stream(req: TribunalStreamRequest):
        run_id, frames = manager.start_run(req)
        return _TribunalStream(frames, media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Tribunal-Run-Id": run_id,
        })

    @app.post("/api/tribunal/stop/{run_id}")
    async def stop(run_id: str):
        return {"run_id": run_id, "stopped": manager.stop_run(run_id)}

    @app.get("/api/history")
    def history():
        return manager.list_history()

    @app.get("/api/history/{run_id}")
    def history_detail(run_id: str):
        record = manager.get_history(run_id)
        if record is None:
            raise HTTPException(status_code=404, detail="未找到该推演记录。")
        return record

    @app.post("/api/export/{run_id}")
    def export(run_id: str):
        markdown = manager.export_markdown(run_id)
        if markdown is None:
            raise HTTPException(status_code=404, detail="未找到该推演记录。")
        return Response(markdown, media_type="text/markdown; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="tribunal_{run_id}.md"',
        })

    web_dir = ROOT / "web"
    if (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    else:
        @app.get("/")
        def index():
            return {"message": "TribunalGraph API 已启动，前端尚未部署。", "docs": "/docs"}

    return app


app = create_app()
