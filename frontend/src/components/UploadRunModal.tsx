import * as Dialog from "@radix-ui/react-dialog";
import {
  CheckCircle2,
  Cpu,
  FileCode2,
  FileText,
  Lock,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { useState } from "react";
import { uploadRunBundle, type UploadRunResponse } from "../lib/api";

export interface ParsedKiCadData {
  components: Array<{
    ref: string;
    value: string;
    footprint: string;
    x?: number;
    y?: number;
  }>;
  nets: string[];
}

export interface UploadedRunContext {
  runId: string;
  boardId: string;
  targetRef: string;
  targetMpn: string;
  kicadHashes: Record<string, string>;
  pdfFiles: Array<{ name: string; size: number; sha256: string }>;
  parsedKicad: ParsedKiCadData;
}

interface UploadRunModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  demoMode: boolean;
  onRunCreated: (ctx: UploadedRunContext) => void;
}

async function sha256Hex(file: File): Promise<string> {
  const buf = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function parseKicadClientSide(text: string): ParsedKiCadData {
  const components: ParsedKiCadData["components"] = [];
  const nets = new Set<string>();

  for (const m of text.matchAll(/\(net\s+\d+\s+"([^"]+)"/g)) {
    if (m[1]) nets.add(m[1]);
  }
  for (const m of text.matchAll(/\(global_label\s+"([^"]+)"/g)) {
    if (m[1]) nets.add(m[1]);
  }

  const blocks = text.split(/(?=\((?:symbol|footprint)\s)/).slice(0, 120);
  for (const blk of blocks) {
    const refM =
      blk.match(/\(property\s+"Reference"\s+"([^"]+)"/) ||
      blk.match(/\(fp_text\s+reference\s+"([^"]+)"/);
    if (!refM || refM[1].startsWith("#")) continue;
    const valM =
      blk.match(/\(property\s+"Value"\s+"([^"]+)"/) ||
      blk.match(/\(fp_text\s+value\s+"([^"]+)"/);
    const fpM =
      blk.match(/\(property\s+"Footprint"\s+"([^"]+)"/) ||
      blk.match(/\(footprint\s+"([^"]+)"/);
    const atM = blk.match(/\(at\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)/);
    components.push({
      ref: refM[1],
      value: valM ? valM[1] : "",
      footprint: fpM ? fpM[1].split(":").pop() ?? "" : "",
      x: atM ? Number(atM[1]) : undefined,
      y: atM ? Number(atM[2]) : undefined,
    });
  }

  return { components: components.slice(0, 40), nets: Array.from(nets).slice(0, 24) };
}

export function UploadRunModal({
  open,
  onOpenChange,
  demoMode,
  onRunCreated,
}: UploadRunModalProps) {
  const [boardId, setBoardId] = useState("sensor-node-rev2");
  const [targetRef, setTargetRef] = useState("U3");
  const [targetMpn, setTargetMpn] = useState("LP2985-33DBVR");
  const [kicadFiles, setKicadFiles] = useState<File[]>([]);
  const [constraintsFile, setConstraintsFile] = useState<File | null>(null);
  const [pcnFile, setPcnFile] = useState<File | null>(null);
  const [pdfFiles, setPdfFiles] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleLoadSample = () => {
    const sampleSch = new File(
      [
        `(kicad_sch (version 20231120)
  (global_label "+5V_IN") (global_label "+3V3_SYS") (global_label "GND") (global_label "EN_LDO")
  (symbol (lib_id "Regulator_Linear:LP2985-33DBVR") (at 120 90 0)
    (property "Reference" "U3") (property "Value" "LP2985-33DBVR") (property "Footprint" "Package_TO_SOT_SMD:SOT-23-5"))
  (symbol (lib_id "Device:C") (at 85 90 0)
    (property "Reference" "C1") (property "Value" "1uF X7R") (property "Footprint" "Capacitor_SMD:C_0603"))
  (symbol (lib_id "Device:C") (at 155 90 0)
    (property "Reference" "C2") (property "Value" "10uF 15mOhm") (property "Footprint" "Capacitor_SMD:C_0805"))
  (symbol (lib_id "MCU_ST:STM32L432KC") (at 190 90 0)
    (property "Reference" "U1") (property "Value" "STM32L432KC") (property "Footprint" "Package_QFP:LQFP-32"))
)`,
      ],
      "sensor-node-rev2.kicad_sch",
      { type: "text/plain" }
    );
    const sampleYaml = new File(
      [
        `board_id: sensor-node-rev2\ntarget_ref: U3\ntarget_mpn: LP2985-33DBVR\nvin_v: { min: 4.5, nom: 5.0, max: 5.25, surge_max: 6.0 }\nvout_v: { nom: 3.3, min_allowed: 3.20, max_allowed: 3.40 }\niout_a: { min: 0.001, cont_max: 0.12, peak_max: 0.18 }\n`,
      ],
      "board_constraints.yaml",
      { type: "text/yaml" }
    );
    const samplePdf = new File(
      ["%PDF-1.4\n% PinProof Sample Candidate Datasheet TPS7A0533PDBVR"],
      "TPS7A0533PDBVR_datasheet.pdf",
      { type: "application/pdf" }
    );
    setKicadFiles([sampleSch]);
    setConstraintsFile(sampleYaml);
    setPdfFiles([samplePdf]);
    setError(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);

    try {
      if (!demoMode) {
        const fd = new FormData();
        fd.append("board_id", boardId);
        fd.append("target_ref", targetRef);
        fd.append("target_mpn", targetMpn);
        kicadFiles.forEach((f) => fd.append("kicad_files", f));
        if (constraintsFile) fd.append("constraints_file", constraintsFile);
        if (pcnFile) fd.append("pcn_file", pcnFile);
        pdfFiles.forEach((f) => fd.append("datasheet_pdfs", f));

        const res: UploadRunResponse = await uploadRunBundle(fd);
        onRunCreated({
          runId: res.run_id,
          boardId: res.board_id,
          targetRef: res.target_ref,
          targetMpn: res.target_mpn,
          kicadHashes: res.kicad_hashes,
          pdfFiles: res.pdf_files,
          parsedKicad: res.parsed_kicad,
        });
        onOpenChange(false);
        return;
      }

      // Client-side / Demo mode SHA-256 + KiCad S-expression parsing
      const kicadHashes: Record<string, string> = {};
      const parsedKicad: ParsedKiCadData = { components: [], nets: [] };

      for (const f of kicadFiles) {
        kicadHashes[f.name] = await sha256Hex(f);
        if (f.name.endsWith(".kicad_sch") || f.name.endsWith(".kicad_pcb")) {
          const text = await f.text();
          const parsed = parseKicadClientSide(text);
          parsedKicad.components.push(...parsed.components);
          parsed.nets.forEach((n) => {
            if (!parsedKicad.nets.includes(n)) parsedKicad.nets.push(n);
          });
        }
      }

      const uploadedPdfs = await Promise.all(
        pdfFiles.map(async (f) => ({
          name: f.name,
          size: f.size,
          sha256: await sha256Hex(f),
        }))
      );

      onRunCreated({
        runId: `run-${Math.random().toString(16).slice(2, 10)}`,
        boardId,
        targetRef,
        targetMpn,
        kicadHashes,
        pdfFiles: uploadedPdfs,
        parsedKicad,
      });
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 bg-black/75 z-40" />
        <Dialog.Content className="fixed left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 w-[640px] max-w-[94vw] max-h-[90vh] overflow-y-auto bg-[#0C1310] border border-[#1B2A23] rounded-xl p-5 z-50">
          <div className="flex items-center justify-between mb-4">
            <Dialog.Title className="text-sm font-bold text-[#F8FAFC] flex items-center gap-2">
              <Upload className="w-4 h-4 text-emerald-400" />
              New Qualification Run — Upload KiCad & Datasheets
            </Dialog.Title>
            <Dialog.Close className="text-[#94A3B8] hover:text-[#F8FAFC] cursor-pointer">
              <X className="w-4 h-4" />
            </Dialog.Close>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <div className="flex items-center justify-between bg-[#050A08] border border-[#1B2A23] rounded-lg px-3 py-2">
              <span className="text-[11px] text-[#94A3B8]">
                Lock original KiCad SHA-256 baseline, parse schematic/PCB, and qualify replacement PDFs.
              </span>
              <button
                type="button"
                onClick={handleLoadSample}
                className="inline-flex items-center gap-1.5 text-[11px] font-semibold px-2.5 py-1 rounded bg-emerald-500/15 border border-emerald-500/35 text-emerald-300 hover:bg-emerald-500/25 shrink-0 cursor-pointer"
              >
                <Sparkles className="w-3 h-3" />
                Load Sample Bundle
              </button>
            </div>

            <div className="grid grid-cols-3 gap-3">
              <label className="block space-y-1">
                <span className="text-[11px] font-medium text-[#94A3B8]">Board ID</span>
                <input
                  type="text"
                  value={boardId}
                  onChange={(e) => setBoardId(e.target.value)}
                  className="w-full bg-[#050A08] border border-[#1B2A23] rounded-lg px-2.5 py-1.5 font-mono text-xs text-[#F8FAFC] focus:outline-none focus:border-emerald-500/50"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-[11px] font-medium text-[#94A3B8]">Target Ref</span>
                <input
                  type="text"
                  value={targetRef}
                  onChange={(e) => setTargetRef(e.target.value)}
                  className="w-full bg-[#050A08] border border-[#1B2A23] rounded-lg px-2.5 py-1.5 font-mono text-xs text-[#F8FAFC] focus:outline-none focus:border-emerald-500/50"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-[11px] font-medium text-[#94A3B8]">Obsolete MPN</span>
                <input
                  type="text"
                  value={targetMpn}
                  onChange={(e) => setTargetMpn(e.target.value)}
                  className="w-full bg-[#050A08] border border-[#1B2A23] rounded-lg px-2.5 py-1.5 font-mono text-xs text-[#F8FAFC] focus:outline-none focus:border-emerald-500/50"
                />
              </label>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <label className="block bg-[#050A08] border border-dashed border-[#24382F] hover:border-emerald-500/45 rounded-lg p-3 cursor-pointer">
                <div className="flex items-center gap-2 text-xs font-semibold text-[#F8FAFC] mb-1">
                  <Cpu className="w-3.5 h-3.5 text-emerald-400" />
                  KiCad 10 Files (.kicad_sch, .kicad_pcb, .kicad_pro)
                </div>
                <input
                  type="file"
                  multiple
                  accept=".kicad_sch,.kicad_pcb,.kicad_pro"
                  onChange={(e) => setKicadFiles(Array.from(e.target.files ?? []))}
                  className="hidden"
                />
                <p className="text-[11px] text-[#64748B]">
                  {kicadFiles.length > 0
                    ? kicadFiles.map((f) => f.name).join(", ")
                    : "Click to select KiCad schematic & PCB files"}
                </p>
              </label>

              <label className="block bg-[#050A08] border border-dashed border-[#24382F] hover:border-emerald-500/45 rounded-lg p-3 cursor-pointer">
                <div className="flex items-center gap-2 text-xs font-semibold text-[#F8FAFC] mb-1">
                  <FileText className="w-3.5 h-3.5 text-amber-400" />
                  Candidate Datasheet PDFs (.pdf)
                </div>
                <input
                  type="file"
                  multiple
                  accept=".pdf"
                  onChange={(e) => setPdfFiles(Array.from(e.target.files ?? []))}
                  className="hidden"
                />
                <p className="text-[11px] text-[#64748B]">
                  {pdfFiles.length > 0
                    ? `${pdfFiles.length} PDF(s): ${pdfFiles.map((f) => f.name).join(", ")}`
                    : "Click to select 1 or more candidate PDFs"}
                </p>
              </label>

              <label className="block bg-[#050A08] border border-dashed border-[#24382F] hover:border-emerald-500/45 rounded-lg p-3 cursor-pointer">
                <div className="flex items-center gap-2 text-xs font-semibold text-[#F8FAFC] mb-1">
                  <FileCode2 className="w-3.5 h-3.5 text-blue-400" />
                  Board Constraints (.yaml / .json)
                </div>
                <input
                  type="file"
                  accept=".yaml,.yml,.json"
                  onChange={(e) => setConstraintsFile(e.target.files?.[0] ?? null)}
                  className="hidden"
                />
                <p className="text-[11px] text-[#64748B]">
                  {constraintsFile ? constraintsFile.name : "Optional: board_constraints.yaml"}
                </p>
              </label>

              <label className="block bg-[#050A08] border border-dashed border-[#24382F] hover:border-emerald-500/45 rounded-lg p-3 cursor-pointer">
                <div className="flex items-center gap-2 text-xs font-semibold text-[#F8FAFC] mb-1">
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                  PCN / EOL Notice (.json)
                </div>
                <input
                  type="file"
                  accept=".json"
                  onChange={(e) => setPcnFile(e.target.files?.[0] ?? null)}
                  className="hidden"
                />
                <p className="text-[11px] text-[#64748B]">
                  {pcnFile ? pcnFile.name : "Optional: pcn_event.json"}
                </p>
              </label>
            </div>

            {error && (
              <div className="text-xs text-red-300 bg-red-500/10 border border-red-500/40 rounded-lg px-3 py-2">
                {error}
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-[#1B2A23]">
              <Dialog.Close className="px-3 py-1.5 rounded-lg text-xs font-medium text-[#94A3B8] hover:text-[#F8FAFC] cursor-pointer">
                Cancel
              </Dialog.Close>
              <button
                type="submit"
                disabled={submitting}
                className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-emerald-500/20 border border-emerald-500/45 text-emerald-300 hover:bg-emerald-500/30 disabled:opacity-50 cursor-pointer"
              >
                <Lock className="w-3.5 h-3.5" />
                {submitting ? "Hashing & Starting..." : "Lock SHA-256 & Start Run"}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
