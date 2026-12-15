#!/usr/bin/env python3
"""Read-only evidence pack: measurements + contact sheets for rendered videos vs channel controls."""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, statistics, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CHANNELS = ('cold_joburg', 'paper_trail', 'klippingsa')


def run(cmd, timeout=1800):
    return subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)


def flat(obj, prefix='', depth=0, out=None, limit=60):
    out = {} if out is None else out
    if len(out) >= limit or depth > 3:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            flat(v, f'{prefix}{k}.', depth + 1, out, limit)
    elif isinstance(obj, list):
        if obj and len(obj) <= 8 and all(isinstance(x, (int, float)) for x in obj):
            out[prefix[:-1]] = obj
        else:
            for i, v in enumerate(obj[:6]):
                flat(v, f'{prefix}{i}.', depth + 1, out, limit)
    elif isinstance(obj, (int, float, bool)) or (isinstance(obj, str) and len(obj) <= 80):
        out[prefix[:-1]] = obj
    return out


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def probe(p):
    r = run(['ffprobe', '-v', 'error', '-show_entries',
             'format=duration,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels',
             '-of', 'json', str(p)], 60)
    try:
        d = json.loads(r.stdout)
    except Exception:
        return {'error': 'ffprobe_failed'}
    v = [s for s in d.get('streams', []) if s.get('codec_type') == 'video']
    a = [s for s in d.get('streams', []) if s.get('codec_type') == 'audio']
    fmt = d.get('format', {})
    return {'duration_s': float(fmt.get('duration', 0) or 0), 'bit_rate': int(fmt.get('bit_rate', 0) or 0),
            'video': v[0] if v else None, 'audio': a[0] if a else None}


def loudness(p):
    r = run(['ffmpeg', '-nostdin', '-hide_banner', '-i', str(p), '-vn', '-af', 'ebur128=peak=true', '-f', 'null', '-'])
    tail = r.stderr.split('Summary:')[-1] if 'Summary:' in r.stderr else ''
    def grab(pat):
        m = re.search(pat, tail)
        return float(m.group(1)) if m else None
    return {'integrated_lufs': grab(r'I:\s+(-?[0-9.]+)\s+LUFS'),
            'lra': grab(r'LRA:\s+(-?[0-9.]+)\s+LU'),
            'true_peak_dbtp': grab(r'Peak:\s+(-?[0-9.]+)\s+dBFS')}


def silence(p, dur):
    r = run(['ffmpeg', '-nostdin', '-hide_banner', '-i', str(p), '-vn', '-af', 'silencedetect=n=-40dB:d=0.7', '-f', 'null', '-'])
    durs = [float(x) for x in re.findall(r'silence_duration:\s*([0-9.]+)', r.stderr)]
    return {'silence_segments': len(durs), 'silence_total_s': round(sum(durs), 2),
            'silence_ratio': round(sum(durs) / dur, 3) if dur else None}


def scenes(p, dur):
    r = run(['ffmpeg', '-nostdin', '-hide_banner', '-i', str(p), '-an', '-vf', "select='gt(scene,0.30)',showinfo", '-f', 'null', '-'])
    ts = [float(x) for x in re.findall(r'pts_time:([0-9.]+)', r.stderr)]
    edges = [0.0] + ts + [dur]
    gaps = [b - a for a, b in zip(edges, edges[1:]) if b > a]
    return {'cuts': len(ts), 'cuts_per_min': round(len(ts) / dur * 60, 2) if dur else None,
            'median_shot_s': round(statistics.median(gaps), 2) if gaps else None}


def black(p):
    r = run(['ffmpeg', '-nostdin', '-hide_banner', '-i', str(p), '-an', '-vf', 'blackdetect=d=0.5:pix_th=0.10', '-f', 'null', '-'])
    durs = [float(x) for x in re.findall(r'black_duration:([0-9.]+)', r.stderr)]
    return {'black_segments': len(durs), 'black_total_s': round(sum(durs), 2)}


def sheet(p, dst, dur, n=12):
    fps = max(0.01, n / max(dur, 1.0))
    run(['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(p),
         '-vf', f'fps={fps:.5f},scale=384:-1,tile=4x3', '-frames:v', '1', str(dst)], 600)
    return str(dst) if dst.is_file() else None


def channel_of(path):
    p = Path(path)
    for part in p.parts:
        for ch in ('cold_joburg', 'paper_trail', 'klippingsa'):
            if part == ch:
                return ch
    for ch in ('cold_joburg', 'paper_trail', 'klippingsa'):
        if p.name.startswith(ch):
            return ch
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--videos-root', type=Path, default=ROOT / 'reports' / 'fresh_candidates')
    ap.add_argument('--out', type=Path, default=ROOT / 'reports' / 'evidence')
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    pack = {'generated': time.strftime('%Y-%m-%d %H:%M:%S'), 'controls': {}, 'candidates': []}

    rr = ROOT / 'reports' / 'fresh_render_report.json'
    if rr.is_file():
        try:
            d = json.loads(rr.read_text(encoding='utf-8-sig'))
            pack['render_report'] = {
                'status': d.get('status'), 'encoder': d.get('encoder'),
                'channels': {k: {'status': v.get('status'), 'voice_status': v.get('voice_status')}
                             for k, v in d.get('channel_results', {}).items()}}
        except Exception as e:
            pack['render_report'] = {'error': str(e)}

    for ch in CHANNELS:
        info = {}
        fp = ROOT / 'styles' / ch / 'control_fingerprint.json'
        if fp.is_file():
            try:
                data = json.loads(fp.read_text(encoding='utf-8-sig'))
                info['references'] = [flat(r, limit=40) for r in data.get('references', [])[:3]]
                info['top_level'] = flat({k: v for k, v in data.items() if k != 'references'}, limit=30)
            except Exception as e:
                info['error'] = str(e)
        cs = ROOT / 'styles' / ch / 'control_contact_sheet.jpg'
        if cs.is_file():
            dst = a.out / f'control_{ch}.jpg'
            shutil.copy2(cs, dst)
            info['contact_sheet'] = str(dst)
        pack['controls'][ch] = info

    videos_root = a.videos_root
    vids = sorted(p for p in videos_root.rglob('*.mp4') if 'render_parts' not in p.parts) if videos_root.is_dir() else []
    if not videos_root.exists() or not vids:
        videos_root = ROOT / 'reports' / 'fresh_candidates'
        print('EVIDENCE_PACK_FALLBACK=fresh_candidates')
        vids = sorted(p for p in videos_root.rglob('*.mp4') if 'render_parts' not in p.parts) if videos_root.is_dir() else []

    stream_failures = []
    lines = []
    for p in vids:
        ch = channel_of(p)
        file_sha256 = sha256_file(p)
        file_bytes = p.stat().st_size

        pr = probe(p)
        dur = float(pr.get('duration_s') or 0.0)
        v_st = pr.get('video') or {}
        a_st = pr.get('audio') or {}

        has_video = pr.get('video') is not None
        has_audio = pr.get('audio') is not None
        streams_ok = bool(has_video and has_audio and dur > 0)
        width = v_st.get('width')
        height = v_st.get('height')
        video_codec = v_st.get('codec_name')
        audio_codec = a_st.get('codec_name')

        if not streams_ok:
            stream_failures.append(str(p))

        candidate_parity = None
        parity_source = None
        qa_status = None

        # (a) existing comparison_<tag>.json
        tag = p.parent.name.split('_')[-1]
        comp = p.parent.parent / f'comparison_{tag}.json'
        comp_dict = None
        if comp.is_file():
            try:
                comp_data = json.loads(comp.read_text(encoding='utf-8-sig'))
                comp_dict = flat(comp_data, limit=40)
                c_par = comp_data.get('candidate_parity')
                if c_par is None and isinstance(comp_data.get('comparison'), dict):
                    c_par = comp_data['comparison'].get('parity_score')
                if c_par is not None:
                    candidate_parity = c_par
                    parity_source = comp.name
            except Exception:
                pass

        # (b) adjacent qa_report.json -> candidate_parity plus a qa_status field
        qa_path = p.parent / 'qa_report.json'
        if qa_path.is_file():
            try:
                qa_data = json.loads(qa_path.read_text(encoding='utf-8-sig'))
                if 'status' in qa_data:
                    qa_status = qa_data.get('status')
                if candidate_parity is None and qa_data.get('candidate_parity') is not None:
                    candidate_parity = qa_data.get('candidate_parity')
                    parity_source = 'qa_report.json'
            except Exception:
                pass

        # (c) live compare()
        if candidate_parity is None and ch:
            fp_path = ROOT / 'styles' / ch / 'control_fingerprint.json'
            if fp_path.is_file():
                try:
                    from tools.quality_loop.control_video_comparator import compare
                    from tools.ingest_control_videos import analyze
                    ctrl = json.loads(fp_path.read_text(encoding='utf-8-sig'))
                    bot, _ = analyze(p)
                    comp_res = compare(ctrl, bot)
                    candidate_parity = comp_res.get('parity_score')
                    parity_source = 'live_compare'
                except Exception:
                    pass

        learned_params = None
        if ch:
            lp_path = ROOT / 'styles' / ch / 'learned_render_params.json'
            if lp_path.is_file():
                try:
                    learned_params = flat(json.loads(lp_path.read_text(encoding='utf-8-sig')), limit=30)
                except Exception:
                    pass

        if p.parent.name == ch:
            sheet_name = f'sheet_{ch}_{p.stem}.jpg'
        else:
            sheet_name = f'sheet_{ch}_{p.parent.name}.jpg'
        contact_sheet_path = sheet(p, a.out / sheet_name, dur)

        rec = {
            'channel': ch,
            'path': str(p),
            'sha256': file_sha256,
            'bytes': file_bytes,
            'streams_ok': streams_ok,
            'width': width,
            'height': height,
            'video_codec': video_codec,
            'audio_codec': audio_codec,
            'candidate_parity': candidate_parity,
            'parity_source': parity_source,
            'qa_status': qa_status,
            'learned_params': learned_params,
            'probe': pr,
            'loudness': loudness(p),
            'silence': silence(p, dur),
            'scenes': scenes(p, dur) if dur else {},
            'black': black(p),
            'contact_sheet': contact_sheet_path,
        }
        if comp_dict is not None:
            rec['comparison'] = comp_dict

        pack['candidates'].append(rec)
        lines.append(
            f"{ch} {p.parent.name} dur={dur:.1f}s {width}x{height} "
            f"LUFS={rec['loudness']['integrated_lufs']} TP={rec['loudness']['true_peak_dbtp']} "
            f"silence_ratio={rec['silence']['silence_ratio']} cuts/min={rec['scenes'].get('cuts_per_min')} "
            f"median_shot={rec['scenes'].get('median_shot_s')} black_s={rec['black']['black_total_s']} "
            f"parity={rec['candidate_parity']}")

    pack['videos_root'] = str(videos_root)
    pack['video_count'] = len(vids)
    pack['stream_failures'] = stream_failures
    pack['upload_flags'] = {
        'SA_BOT_NO_UPLOAD': os.environ.get('SA_BOT_NO_UPLOAD'),
        'SA_BOT_NO_PUBLISH': os.environ.get('SA_BOT_NO_PUBLISH'),
    }

    manifest_path = (a.out / 'evidence_pack.json').resolve()
    manifest_path.write_text(json.dumps(pack, indent=2) + '\n', encoding='utf-8')
    (a.out / 'evidence_summary.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    if lines:
        print('\n'.join(lines))
    print(f'EVIDENCE_MANIFEST={manifest_path}')

    if len(vids) == 0:
        print('EVIDENCE_PACK=FAIL reason=no_videos')
        sys.exit(2)
    elif stream_failures:
        print(f'EVIDENCE_PACK=FAIL reason=stream_failures_{len(stream_failures)}')
        sys.exit(2)
    else:
        print(f'EVIDENCE_PACK=PASS videos={len(vids)} out={a.out}')
        sys.exit(0)


if __name__ == '__main__':
    main()
