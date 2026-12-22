import { Film, ImagePlus, MapPin, Paperclip, X } from "lucide-react";
import { useState } from "react";

import api from "../lib/api.js";
import { prepareUpload } from "../lib/upload.js";
import { inputCls } from "./RequestSheet.jsx";

export const MAX_IMAGES = 8;
export const MAX_CCTV = 3;
const MAX_CCTV_BYTES = 50 * 1024 * 1024;
const CCTV_TYPES = ["video/mp4", "video/quicktime", "video/webm", "video/x-matroska"];

// One quick GPS read when a photo is added. Never blocks: no permission or no signal just means no geotag.
function readPosition() {
  return new Promise((resolve) => {
    if (!navigator.geolocation) return resolve(null);
    setTimeout(() => resolve(null), 10000); // an unanswered permission prompt must not hold the photo back
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ latitude: p.coords.latitude, longitude: p.coords.longitude, accuracy_m: p.coords.accuracy }),
      () => resolve(null),
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 },
    );
  });
}

/** Picker state lives in the parent so it can upload on submit. items: { file, geo?, footageTime? } */
export function EvidencePicker({ images, setImages, clips, setClips, imageLabel = "Add photo", allowCctv = true, setError }) {
  const [locating, setLocating] = useState(false);

  const addImages = async (fileList) => {
    const picked = Array.from(fileList || []);
    const files = picked.filter((f) => f.type.startsWith("image/"));
    if (files.length < picked.length) setError?.("Only photos can be added here (JPG or PNG). For a PDF or document, take a screenshot of it and add that.");
    if (!files.length) return;
    if (images.length + files.length > MAX_IMAGES) { setError?.(`At most ${MAX_IMAGES} photos`); return; }
    setLocating(true);
    const geo = await readPosition();
    setLocating(false);
    setImages([...images, ...files.map((file) => ({ file, geo, takenAt: file.lastModified ? new Date(file.lastModified).toISOString() : new Date().toISOString() }))]);
  };

  const addClip = (file) => {
    if (!file) return;
    if (clips.length >= MAX_CCTV) { setError?.(`At most ${MAX_CCTV} CCTV clips`); return; }
    if (!CCTV_TYPES.includes(file.type)) { setError?.("CCTV must be a video file (MP4, MOV or WebM)"); return; }
    if (file.size > MAX_CCTV_BYTES) { setError?.("That clip is over 50 MB — trim it to the part that matters"); return; }
    setClips([...clips, { file, footageTime: "" }]);
  };

  return (
    <div className="space-y-3">
      <div>
        <div className="flex flex-wrap gap-2">
          {images.map((it, i) => (
            <span key={i} className="inline-flex items-center gap-1.5 rounded-sm border border-ink/15 bg-manila/40 pl-2 pr-1 py-1 text-xs text-ink/75 max-w-[14rem]">
              <Paperclip size={11} className="flex-shrink-0" />
              <span className="truncate">{it.file.name}</span>
              {it.geo && <MapPin size={11} className="text-jade-700 flex-shrink-0" aria-label="Location captured" />}
              <button type="button" onClick={() => setImages(images.filter((_, j) => j !== i))} className="p-1 text-rust-500" aria-label={`Remove ${it.file.name}`}><X size={12} /></button>
            </span>
          ))}
        </div>
        {images.length < MAX_IMAGES && (
          <label className="mt-2 flex items-center gap-2 w-full rounded-sm border border-dashed border-ink/25 bg-manila/40 px-3 py-3 text-sm text-ink/70 cursor-pointer hover:bg-manila/70 transition-colors">
            <ImagePlus size={15} className="flex-shrink-0" />
            <span className="flex-1">{locating ? "Getting location…" : `${imageLabel} (${images.length}/${MAX_IMAGES}, add as many as you need)`}</span>
            <input type="file" accept="image/*" multiple className="hidden" onChange={(e) => { addImages(e.target.files); e.target.value = ""; }} />
          </label>
        )}
        <p className="text-[11px] text-ink/60 mt-1">Your phone's location is saved with each photo when you allow it.</p>
      </div>

      {allowCctv && (
        <div>
          {clips.map((c, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2 mb-2 rounded-sm border border-ink/15 bg-manila/40 px-2 py-1.5 text-xs">
              <Film size={13} className="flex-shrink-0" />
              <span className="truncate max-w-[10rem]">{c.file.name}</span>
              <label className="flex items-center gap-1.5 text-ink/70">Time on the footage
                <input type="text" required placeholder="e.g. 09:42 AM" value={c.footageTime}
                  onChange={(e) => setClips(clips.map((x, j) => (j === i ? { ...x, footageTime: e.target.value } : x)))}
                  className={`${inputCls} !py-1 !px-2 w-28`} />
              </label>
              <button type="button" onClick={() => setClips(clips.filter((_, j) => j !== i))} className="p-1 text-rust-500 ml-auto" aria-label="Remove clip"><X size={12} /></button>
            </div>
          ))}
          {clips.length < MAX_CCTV && (
            <label className="flex items-center gap-2 w-full rounded-sm border border-dashed border-ink/25 bg-manila/40 px-3 py-3 text-sm text-ink/70 cursor-pointer hover:bg-manila/70 transition-colors">
              <Film size={15} className="flex-shrink-0" />
              <span className="flex-1">Add CCTV video (up to 50 MB, only HR can view it)</span>
              <input type="file" accept="video/*" className="hidden" onChange={(e) => { addClip(e.target.files?.[0]); e.target.value = ""; }} />
            </label>
          )}
        </div>
      )}
    </div>
  );
}

async function putClip(file) {
  const { data } = await api.post("/api/disputes/cctv-upload-url", { filename: file.name, content_type: file.type });
  const form = new FormData();
  form.append("cacheControl", "3600");
  form.append("", file);
  const res = await fetch(data.signed_url, { method: "PUT", body: form, headers: { "x-upsert": "false" } });
  if (!res.ok) throw new Error("The CCTV clip could not be uploaded, please try again");
  return data.path;
}

/** Uploads everything and returns the attachment records the API expects. Throws a readable Error on failure. */
export async function uploadEvidence(images, clips) {
  const out = [];
  for (const it of images) {
    const prepared = await prepareUpload(it.file);
    const up = (await api.post("/api/disputes/upload", prepared)).data;
    out.push({
      kind: "image", path: up.path, filename: up.filename, content_type: prepared.content_type, taken_at: it.takenAt,
      latitude: it.geo?.latitude ?? null, longitude: it.geo?.longitude ?? null, accuracy_m: it.geo?.accuracy_m ?? null,
    });
  }
  for (const c of clips) {
    if (!c.footageTime.trim()) throw new Error("Enter the time shown on each CCTV clip");
    const path = await putClip(c.file);
    out.push({ kind: "cctv", path, filename: c.file.name, content_type: c.file.type, footage_time: c.footageTime.trim() });
  }
  return out;
}

const REC_STYLE = { approve: "bg-jade-50 text-jade-700 border-jade-600/40", reject: "bg-rust-50 text-rust-500 border-rust-500/40", review: "bg-ink/5 text-ink/70 border-ink/20" };
const REC_LABEL = { approve: "AI suggests: approve", reject: "AI suggests: reject", review: "AI suggests: check yourself" };

/** What the AI suggests HR does with a request, from the attached proof. Advice only. */
export function RecommendationBadge({ rec }) {
  if (!rec) return null;
  return <span className={`inline-block mr-1.5 px-1.5 py-0.5 rounded-sm border text-[10px] font-semibold ${REC_STYLE[rec] || REC_STYLE.review}`}>{REC_LABEL[rec] || REC_LABEL.review}</span>;
}

/** Read-only list of a dispute's files (photos open in a new tab; CCTV shows the typed footage time). */
export function AttachmentLinks({ attachments }) {
  const list = (attachments || []).filter((a) => a.url);
  if (!list.length) return null;
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1 mt-1">
      {list.map((a) => (
        <a key={a.id} href={a.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-jade-700 hover:underline">
          {a.kind === "cctv" ? <Film size={11} /> : <Paperclip size={11} />}
          {a.kind === "cctv" ? `CCTV ${a.footage_time || ""}`.trim() : a.filename || "Photo"}
          {a.latitude != null && (
            <span className="inline-flex items-center gap-0.5 text-ink/60" title={`${a.latitude.toFixed(5)}, ${a.longitude.toFixed(5)}${a.accuracy_m ? ` (±${Math.round(a.accuracy_m)} m)` : ""}`}>
              <MapPin size={10} />
            </span>
          )}
        </a>
      ))}
      {list.filter((a) => a.ai_check).map((a) => (
        <p key={`ai-${a.id}`} className={`basis-full text-[11px] ${a.ai_check.status === "differs" ? "text-red-700" : a.ai_check.status === "matches" ? "text-jade-700" : "text-ink/60"}`}>
          <RecommendationBadge rec={a.ai_check.recommendation} />
          AI read of photo: {a.ai_check.text}{a.ai_check.recommendation_reason ? ` ${a.ai_check.recommendation_reason}` : ""} <span className="text-ink/40">(a machine reading, the decision is yours)</span>
        </p>
      ))}
    </div>
  );
}

/** Add more evidence to an existing dispute (the employee while pending, or HR any time). */
export function AddEvidence({ disputeId, canCctv, onDone }) {
  const [open, setOpen] = useState(false);
  const [images, setImages] = useState([]);
  const [clips, setClips] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const save = async () => {
    setBusy(true); setError("");
    try {
      const atts = await uploadEvidence(images, clips);
      if (!atts.length) { setError("Add a photo or a clip first"); return; }
      await api.post(`/api/disputes/${disputeId}/attachments`, atts);
      setImages([]); setClips([]); setOpen(false);
      onDone?.();
    } catch (err) {
      setError(err.response?.data?.detail || err.message || "Could not add the files");
    } finally { setBusy(false); }
  };

  if (!open) return <button type="button" onClick={() => setOpen(true)} className="text-xs font-semibold text-jade-700 hover:underline mt-1">+ Add photos{canCctv ? " / CCTV" : ""}</button>;
  return (
    <div className="mt-2 space-y-2 max-w-sm">
      <EvidencePicker images={images} setImages={setImages} clips={clips} setClips={setClips} allowCctv={canCctv} setError={setError} />
      {error && <p role="alert" className="text-xs text-rust-500">{error}</p>}
      <div className="flex gap-3">
        <button type="button" disabled={busy} onClick={save} className="bg-ledger-800 text-manila px-3 py-1.5 rounded-sm text-xs font-semibold disabled:opacity-50">{busy ? "Uploading…" : "Save files"}</button>
        <button type="button" onClick={() => setOpen(false)} className="text-xs text-ink/70">Cancel</button>
      </div>
    </div>
  );
}
