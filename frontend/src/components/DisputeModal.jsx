import { AlarmClock, CalendarX, Flag, HelpCircle, LogIn, LogOut, Plane, Repeat } from "lucide-react";
import { useEffect, useState } from "react";

import api from "../lib/api.js";
import TimeAmPm from "./TimeAmPm.jsx";
import { EvidencePicker, uploadEvidence } from "./EvidenceFiles.jsx";
import { formatDate } from "../lib/format.js";
import RequestSheet, {
  ChoiceCard, ErrorNote, QuickPick, SectionLabel, SubmitRow, SuggestChips, inputCls, shiftDays,
} from "./RequestSheet.jsx";

const ISSUES = [
  { value: "missed_clock_out", icon: LogOut, title: "Forgot to clock out" },
  { value: "missed_clock_in", icon: LogIn, title: "Forgot to clock in" },
  { value: "both", icon: Repeat, title: "Forgot both" },
  { value: "late_coming", icon: AlarmClock, title: "Wrongly marked late" },
  { value: "weekly_off", icon: CalendarX, title: "Sunday marked absent" },
  { value: "leave", icon: Plane, title: "Leave marked wrongly" },
  { value: "other", icon: HelpCircle, title: "Something else" },
];

const REASON_SUGGESTIONS = ["Biometric wasn't working", "Forgot to punch", "Was at another store"];
const MIN_REASON_CHARS = 50;
const LEAVE_OUTCOMES = [
  { value: "worked", label: "I worked that day", hint: "Leave is not charged and the day shows present. Needs proof, like a punch dispute." },
  { value: "worked_half", label: "I worked half the day", hint: "That day becomes a Half Day: 0.5 Paid Leave is charged, the rest of your leave stays. Needs proof." },
  { value: "holiday", label: "It was a holiday", hint: "Leave is not charged. HR checks it against the holiday list." },
  { value: "manager_approved", label: "My manager approved my leave", hint: "The leave is recorded and charged to your Leave Ledger once your manager or HR confirms." },
  { value: "comp_off", label: "Use my comp-off for this day", hint: "One comp-off credit is used if you have one and the day is allowed." },
];
const PROOF_OPTIONS = [
  { value: "cctv", label: "CCTV clip or CCTV screen photo", hint: "The camera date and time must be visible" },
  { value: "selfie", label: "Selfie with location and time", hint: "Attach the photo below" },
  { value: "geotag", label: "Geotag check-in", hint: "We check your check-in for that day" },
];

const dayLabel = (iso, today) => {
  if (iso === today) return "Today";
  if (iso === shiftDays(today, -1)) return "Yesterday";
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
};

export default function DisputeModal({ date: initialDate, onClose, onSubmitted, defaultIssue }) {
  const [date, setDate] = useState(initialDate);
  const [issueType, setIssueType] = useState(defaultIssue || "missed_clock_out");
  const [claimedIn, setClaimedIn] = useState("");
  const [claimedOut, setClaimedOut] = useState("");
  const [outDate, setOutDate] = useState(initialDate);
  useEffect(() => { setOutDate((o) => (o < date ? date : o)); }, [date]);
  const [reason, setReason] = useState("");
  const [delayReason, setDelayReason] = useState("");
  const [images, setImages] = useState([]);
  const [clips, setClips] = useState([]);
  const [proofKind, setProofKind] = useState("");
  const [leaveOutcome, setLeaveOutcome] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [policy, setPolicy] = useState(null);
  const [rejected, setRejected] = useState(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    api.get("/api/disputes/policy").then(({ data }) => setPolicy(data)).catch(() => {});
  }, []);
  const tooOld = policy && date < policy.earliest_date;
  const daysLate = policy ? Math.round((new Date(policy.today) - new Date(date)) / 86400000) : 0;
  const needsDelay = policy && daysLate > (policy.delay_reason_after_days ?? 1);
  const delayWords = (delayReason.match(/[A-Za-z0-9']+/g) || []).length;
  const minWords = policy?.delay_reason_min_words ?? 8;

  // Missed-punch and late disputes need proof (CCTV clip, selfie with location and time, or a geotag check-in).
  // A photo of the attendance register is NOT accepted. Leave / weekly off / other need the reason only.
  const needsProof = ["missed_clock_in", "missed_clock_out", "both", "late_coming"].includes(issueType) || (issueType === "leave" && ["worked", "worked_half"].includes(leaveOutcome));
  const photoOptional = !(needsProof && proofKind === "selfie");
  const reasonChars = reason.trim().length;
  const needsIn = issueType === "missed_clock_in" || issueType === "both" || issueType === "late_coming";
  const needsOut = issueType === "missed_clock_out" || issueType === "both";

  const recentDays = policy?.today
    ? Array.from({ length: Math.min((policy.max_age_days ?? 7) + 1, 8) }, (_, i) => shiftDays(policy.today, -i))
    : [];

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (reasonChars < MIN_REASON_CHARS) {
      setError(`Please explain in more detail: at least ${MIN_REASON_CHARS} characters (you wrote ${reasonChars}).`);
      return;
    }
    if (issueType === "leave" && !leaveOutcome) {
      setError("Choose what you are asking for: I worked, it was a holiday, my manager approved the leave, or use my comp-off.");
      return;
    }
    if (needsProof && !proofKind) {
      setError("Choose what proof you are giving: a CCTV clip, a selfie with location and time, or a geotag check-in.");
      return;
    }
    if (needsProof && proofKind === "selfie" && !images.length) {
      setError("Please attach the selfie (it must show your location and the time).");
      return;
    }
    if (needsProof && proofKind === "cctv" && !clips.length && !images.length) {
      setError("Please attach the CCTV clip, or a photo of the CCTV screen.");
      return;
    }
    if (needsDelay && (delayWords < minWords || delayReason.trim().length < 40)) {
      setError(`Please explain why this wasn't raised sooner — at least ${minWords} words.`);
      return;
    }
    setBusy(true);
    try {
      // The first photo stays the dispute's main photo (what older screens show); everything else rides as evidence.
      const all = await uploadEvidence(images, clips);
      const firstImage = all.find((a) => a.kind === "image");
      const uploaded = firstImage ? { path: firstImage.path, filename: firstImage.filename } : { path: "", filename: null };
      const extra = all.filter((a) => a !== firstImage);
      const { data: created } = await api.post("/api/me/disputes", {
        date,
        issue_type: issueType,
        claimed_in: needsIn && claimedIn ? `${claimedIn}:00` : null,
        claimed_out: needsOut && claimedOut ? `${claimedOut}:00` : null,
        claimed_out_date: needsOut && claimedOut && outDate !== date ? outDate : null,
        reason,
        delay_reason: needsDelay ? delayReason.trim() : "",
        photo_path: uploaded.path,
        proof_kind: needsProof ? proofKind : "",
        leave_outcome: issueType === "leave" ? leaveOutcome : "",
        photo_filename: uploaded.filename,
        attachments: extra,
      });
      if (created?.auto_rejected) {
        setRejected(created.auto_reject_reason);
        return;
      }
      setDone(true);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || "Could not send — please try again");
    } finally {
      setBusy(false);
    }
  };

  const issueTitle = ISSUES.find((i) => i.value === issueType)?.title;

  return (
    <RequestSheet
      icon={Flag}
      accent="ochre"
      eyebrow="Fix my attendance"
      title={`Something wrong on ${formatDate(date)}?`}
      onClose={onClose}
      progress={!rejected && {
        done: (reasonChars >= MIN_REASON_CHARS ? 1 : 0) + (needsProof && proofKind ? 1 : 0)
          + (needsDelay && delayWords >= minWords && delayReason.trim().length >= 40 ? 1 : 0),
        total: 1 + (needsProof ? 1 : 0) + (needsDelay ? 1 : 0),
      }}
      done={done && {
        title: "Thanks, HR has it",
        text: `"${issueTitle}" for ${formatDate(date)}.`,
        next: [
          "The day shows as Reported in your attendance meanwhile.",
          "HR's decision appears under My attendance disputes.",
          "If it is rejected, you can appeal once from that list.",
        ],
        onDone: onSubmitted,
      }}
      footer={!rejected && <SubmitRow form="dispute-form" onCancel={onClose} busy={busy} label="Send to HR" />}
    >
      {rejected ? (
        <div>
          <p className="text-sm font-semibold text-rust-500 mb-2">This was rejected by the attendance policy</p>
          <p className="text-sm text-ink/80 border-l-2 border-rust-500 pl-2.5 mb-3">{rejected}</p>
          <p className="text-xs text-ink/60 mb-5">It is saved in your list, and you can appeal it once if you think it is wrong. An appeal is reviewed by a person.</p>
          <div className="flex justify-end">
            <button onClick={onSubmitted} className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors">OK</button>
          </div>
        </div>
      ) : (
        <form id="dispute-form" onSubmit={submit}>
          <SectionLabel>Which day?</SectionLabel>
          {recentDays.length > 0 && (
            <div className="mb-2">
              <QuickPick value={date} onPick={setDate} options={recentDays.map((d) => ({ value: d, label: dayLabel(d, policy.today) }))} />
            </div>
          )}
          <div className="flex items-center gap-2 mb-1">
            <label htmlFor="dispute_date" className="text-[11px] text-ink/60">or pick a date</label>
            <input id="dispute_date" type="date" required value={date} max={policy?.today}
              onChange={(e) => e.target.value && setDate(e.target.value)}
              className={`${inputCls} font-nums !w-auto !py-1.5`} />
          </div>
          <p className="text-[11px] text-ink/55 mb-2">For a shift that ran past midnight, choose the day it started.</p>
          {needsDelay && (
            <p className="text-xs mb-2 rounded-sm px-3 py-2 text-ochre-700 bg-ochre-50">
              {`This is ${daysLate} days ago, so you need to say why it wasn't raised sooner (box below).`}
              {tooOld && ` Disputes should be raised within ${policy.max_age_days} days, so HR may reject it.`}
            </p>
          )}

          <div className="mt-4">
            <SectionLabel>What went wrong?</SectionLabel>
            <div className="grid grid-cols-2 gap-2 mb-5">
              {ISSUES.map((i) => (
                <ChoiceCard key={i.value} selected={issueType === i.value} onClick={() => setIssueType(i.value)} icon={i.icon} title={i.title} />
              ))}
            </div>
          </div>

          {(needsIn || needsOut) && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-5">
              {needsIn && (
                <div>
                  <SectionLabel htmlFor="claimed_in">I actually arrived at</SectionLabel>
                  <TimeAmPm id="claimed_in" value={claimedIn} onChange={setClaimedIn} />
                </div>
              )}
              {needsOut && (
                <div>
                  <SectionLabel htmlFor="claimed_out">I actually left at</SectionLabel>
                  <TimeAmPm id="claimed_out" value={claimedOut} onChange={setClaimedOut} />
                  <label className="flex items-center gap-2 mt-1 py-2 text-[11px] text-ink/65 cursor-pointer">
                    <input type="checkbox" checked={outDate !== date}
                      onChange={(e) => setOutDate(e.target.checked ? shiftDays(date, 1) : date)} />
                    Left after midnight (next day)
                  </label>
                </div>
              )}
            </div>
          )}

          {issueType === "leave" && (
            <>
              <SectionLabel required>What are you asking for?</SectionLabel>
              <div className="space-y-1.5 mb-4" role="radiogroup" aria-label="Leave dispute outcome">
                {LEAVE_OUTCOMES.map((o) => (
                  <label key={o.value} className={`flex items-start gap-2 rounded-sm border px-3 py-2 text-sm cursor-pointer ${leaveOutcome === o.value ? "border-jade-600 bg-jade-50" : "border-ink/15"}`}>
                    <input type="radio" name="leave_outcome" value={o.value} checked={leaveOutcome === o.value} onChange={() => setLeaveOutcome(o.value)} className="mt-1" />
                    <span><span className="font-semibold text-ink">{o.label}</span><span className="block text-[11px] text-ink/60">{o.hint}</span></span>
                  </label>
                ))}
              </div>
            </>
          )}
          <SectionLabel htmlFor="dispute_reason" required>What happened?</SectionLabel>
          <SuggestChips options={REASON_SUGGESTIONS} value={reason} onPick={setReason} label="Common reasons" />
          <textarea id="dispute_reason" required rows={2} className={`${inputCls} mb-4`}
            placeholder="Say what happened, where you were and who can confirm it"
            value={reason} onChange={(e) => setReason(e.target.value)} />
          <p className={`text-[11px] -mt-3 mb-4 ${reasonChars >= MIN_REASON_CHARS ? "text-jade-700" : "text-ink/60"}`}>{reasonChars} of {MIN_REASON_CHARS} characters minimum</p>

          {needsDelay && (
            <div className="mb-4">
              <SectionLabel htmlFor="dispute_delay_reason" required>Why are you raising this {daysLate} days later?</SectionLabel>
              <textarea id="dispute_delay_reason" required rows={3} className={inputCls}
                placeholder="What happened, why you couldn't raise it earlier, and when you found out"
                value={delayReason} onChange={(e) => setDelayReason(e.target.value)} />
              <p className={`text-[11px] mt-1 ${delayWords >= minWords ? "text-jade-700" : "text-ink/60"}`}>{delayWords} of {minWords} words minimum</p>
            </div>
          )}

          {needsProof ? (
            <>
              <SectionLabel required>Your proof</SectionLabel>
              <div className="space-y-1.5 mb-3" role="radiogroup" aria-label="Kind of proof">
                {PROOF_OPTIONS.map((o) => (
                  <label key={o.value} className={`flex items-start gap-2 rounded-sm border px-3 py-2 text-sm cursor-pointer ${proofKind === o.value ? "border-jade-600 bg-jade-50" : "border-ink/15"}`}>
                    <input type="radio" name="proof_kind" value={o.value} checked={proofKind === o.value} onChange={() => setProofKind(o.value)} className="mt-1" />
                    <span><span className="font-semibold text-ink">{o.label}</span><span className="block text-[11px] text-ink/60">{o.hint}</span></span>
                  </label>
                ))}
              </div>
              {proofKind === "cctv" && (
                <p className="text-[11px] text-ink/70 bg-manila/60 rounded-sm px-3 py-2 mb-2">
                  Play the footage on the CCTV screen, then photograph it or record 10 to 20 seconds with your phone. You and the camera&apos;s date and time must be clearly visible.
                </p>
              )}
              <p className="text-[11px] text-rust-500 mb-2">A photo of the attendance register is not accepted as proof.</p>
              <EvidencePicker images={images} setImages={setImages} clips={clips} setClips={setClips}
                imageLabel={proofKind === "selfie" ? "Take your selfie" : proofKind === "cctv" ? "Attach a photo of the CCTV screen" : "Attach screenshots of chats or other photos (optional)"} allowCctv={proofKind === "cctv" || proofKind === "selfie"} setError={setError} />
            </>
          ) : (
            <>
              <SectionLabel optional>Screenshots of chats or supporting photos</SectionLabel>
              <EvidencePicker images={images} setImages={setImages} clips={clips} setClips={setClips} imageLabel="Attach screenshots of chats or photos" setError={setError} />
            </>
          )}

          <ErrorNote>{error}</ErrorNote>
        </form>
      )}
    </RequestSheet>
  );
}
