# -*- coding: utf-8 -*-
# Ce fichier utilise le code de Seed-VC (https://github.com/Plachtaa/seed-vc), publié sous licence GPL-3.0 ;
# il est lui-même distribué sous licence GPL-3.0. Il tourne dans un processus séparé de Moby.
"""Voix → voix : le timbre change, la mélodie, le rythme et les intentions de la prise d'origine restent."""
import os
import types
import sys

import numpy as np
import torch
import torchaudio
import yaml

# Seed-VC importe un module de quantification qui ne sert pas avec ce modèle : on évite d'installer tout un paquet pour ça
for _n in ("dac", "dac.nn", "dac.nn.quantize"):
    sys.modules.setdefault(_n, types.ModuleType(_n))
sys.modules["dac.nn.quantize"].VectorQuantize = object

SR, HOP = 44100, 512


def load(path, sr):
    import soundfile as sf
    x, r = sf.read(path, dtype="float32", always_2d=True)
    x = torch.from_numpy(x.mean(axis=1))
    return torchaudio.functional.resample(x, r, sr, lowpass_filter_width=64) if r != sr else x


class Converter:
    def __init__(self, base, dev):
        from modules.commons import build_model, load_checkpoint, recursive_munch
        from modules.campplus.DTDNN import CAMPPlus
        from modules.bigvgan import bigvgan
        from modules.audio import mel_spectrogram
        from modules.rmvpe import RMVPE
        from transformers import AutoFeatureExtractor, WhisperModel
        self.dev = torch.device(dev)
        p = lambda n: os.path.join(base, "modeles", n)
        with open(os.path.join(base, "code", "configs", "presets", "config_dit_mel_seed_uvit_whisper_base_f0_44k.yml"), encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        self.model = build_model(recursive_munch(cfg["model_params"]), stage="DiT")
        self.model, _, _, _ = load_checkpoint(self.model, None, p("seedvc_f0_44k.pth"), load_only_params=True, ignore_modules=[],
                                              is_distributed=False)
        for k in self.model:
            self.model[k].eval().to(self.dev)
        self.model.cfm.estimator.setup_caches(max_batch_size=1, max_seq_length=8192)
        s = cfg["preprocess_params"]["spect_params"]
        self.mel = lambda x: mel_spectrogram(x, n_fft=s["n_fft"], win_size=s["win_length"], hop_size=HOP, num_mels=s["n_mels"],
                                             sampling_rate=SR, fmin=0, fmax=None, center=False)
        half = dev == "cuda"
        self.whisper = WhisperModel.from_pretrained(p("whisper-small"), dtype=torch.float16 if half else torch.float32).to(self.dev)
        del self.whisper.decoder
        self.feat = AutoFeatureExtractor.from_pretrained(p("whisper-small"))
        self.spk = CAMPPlus(feat_dim=80, embedding_size=192)
        self.spk.load_state_dict(torch.load(p("campplus_cn_common.bin"), map_location="cpu"))
        self.spk.eval().to(self.dev)
        self.voc = bigvgan.BigVGAN(bigvgan.load_hparams_from_json(p("bigvgan_config.json")), use_cuda_kernel=False)
        self.voc.load_state_dict(torch.load(p("bigvgan_generator.pt"), map_location="cpu")["generator"])
        self.voc.remove_weight_norm()
        self.voc.eval().to(self.dev)
        self.f0 = RMVPE(p("rmvpe.pt"), is_half=False, device=self.dev)

    def _content(self, x16):
        """Ce qui est dit (sans le timbre) : fenêtres de 30 s qui se recouvrent de 5 s."""
        win, over = 16000 * 30, 16000 * 5
        out, pos = [], 0
        while pos < x16.size(-1):
            a = max(0, pos - over)
            c = x16[a:a + win]
            q = self.feat([c.cpu().numpy()], return_tensors="pt", return_attention_mask=True, sampling_rate=16000)
            f = self.whisper._mask_input_features(q.input_features, attention_mask=q.attention_mask).to(self.dev)
            h = self.whisper.encoder(f.to(self.whisper.encoder.dtype), return_dict=True).last_hidden_state.float()
            h = h[:, :c.size(-1) // 320 + 1]
            out.append(h[:, (pos - a) // 320:])
            pos = a + win
        return torch.cat(out, dim=1)

    @torch.inference_mode()
    def __call__(self, src, ref, steps=30, auto=True, semitones=0.0, progress=None):
        dev = self.dev
        x, y = load(src, SR)[None].to(dev), load(ref, SR)[: SR * 20][None].to(dev)
        x16, y16 = (torchaudio.functional.resample(v, SR, 16000) for v in (x, y))
        cx, cy = self._content(x16[0]), self._content(y16[0])
        mx, my = self.mel(x.float()), self.mel(y.float())
        fb = torchaudio.compliance.kaldi.fbank(y16, num_mel_bins=80, dither=0, sample_frequency=16000)
        style = self.spk((fb - fb.mean(dim=0, keepdim=True)).unsqueeze(0))
        fy = torch.from_numpy(self.f0.infer_from_audio(y16[0], thred=0.03)).float().to(dev)[None]
        fx = torch.from_numpy(self.f0.infer_from_audio(x16[0], thred=0.03)).float().to(dev)[None]
        vx, vy = fx > 1, fy > 1
        sh = fx.clone()
        if vx.any():
            k = (torch.log(fy[vy]).median() - torch.log(fx[vx]).median()) if auto and vy.any() else torch.tensor(0.0, device=dev)
            sh[vx] = fx[vx] * torch.exp(k) * 2 ** (semitones / 12)      # même mélodie, posée à la hauteur de la nouvelle voix
        reg = self.model.length_regulator
        cond = reg(cx, ylens=torch.LongTensor([mx.size(2)]).to(dev), n_quantizers=3, f0=sh)[0]
        prompt = reg(cy, ylens=torch.LongTensor([my.size(2)]).to(dev), n_quantizers=3, f0=fy)[0]
        room, over = SR // HOP * 30 - my.size(2), 16
        done, out, tail = 0, [], None
        n = cond.size(1)
        fade = np.cos(np.linspace(np.pi / 2, 0, over * HOP)) ** 2
        while done < n:
            part = cond[:, done:done + room]
            last = done + room >= n
            cat = torch.cat([prompt, part], dim=1)
            with torch.autocast(device_type=dev.type, dtype=torch.float16, enabled=dev.type == "cuda"):
                m = self.model.cfm.inference(cat, torch.LongTensor([cat.size(1)]).to(dev), my, style, None, steps, inference_cfg_rate=0.7)
            w = self.voc(m[:, :, my.size(-1):].float())[0, 0].cpu().numpy()
            if tail is not None:
                k = min(len(w), len(tail))
                w[:k] = w[:k] * fade[:k] + tail[:k] * (1 - fade[:k])
            if last:
                out.append(w)
                break
            out.append(w[:-over * HOP])
            tail = w[-over * HOP:]
            done += m.size(2) - my.size(2) - over
            if progress:
                progress(min(0.99, done / n))
        return np.concatenate(out)[: x.size(1)], SR
