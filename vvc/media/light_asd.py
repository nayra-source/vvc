"""Local Light-ASD (CVPR 2023) PyTorch model, MFCC extractor, and weight manager.

Ported from Junhua-Liao/Light-ASD (MIT License) for 100% local audio-visual
active speaker detection on Apple Silicon MPS, CUDA, or CPU.
"""
from __future__ import annotations

import logging
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import scipy.fftpack
import torch
import torch.nn as nn

from vvc.platform_utils import assets_dir, bundled_models_dir

logger = logging.getLogger("vvc.media.light_asd")

LIGHT_ASD_WEIGHT_NAME = "light_asd_ava.model"
LIGHT_ASD_WEIGHT_URL = (
    "https://raw.githubusercontent.com/Junhua-Liao/Light-ASD/main/weight/pretrain_AVA_CVPR.model"
)


# --------------------------------------------------------------------------- #
# Light-ASD Network Architecture (exact parameter names for pretrain_AVA_CVPR)
# --------------------------------------------------------------------------- #
class AudioBlock(nn.Module):
    def __init__(self, in_channels: int, out_channels: int) -> None:
        super().__init__()
        self.relu = nn.ReLU()
        self.m_3 = nn.Conv2d(in_channels, out_channels, kernel_size=(3, 1), padding=(1, 0), bias=False)
        self.bn_m_3 = nn.BatchNorm2d(out_channels, momentum=0.01, eps=0.001)
        self.t_3 = nn.Conv2d(out_channels, out_channels, kernel_size=(1, 3), padding=(0, 1), bias=False)
        self.bn_t_3 = nn.BatchNorm2d(out_channels, momentum=0.01, eps=0.001)

        self.m_5 = nn.Conv2d(in_channels, out_channels, kernel_size=(5, 1), padding=(2, 0), bias=False)
        self.bn_m_5 = nn.BatchNorm2d(out_channels, momentum=0.01, eps=0.001)
        self.t_5 = nn.Conv2d(out_channels, out_channels, kernel_size=(1, 5), padding=(0, 2), bias=False)
        self.bn_t_5 = nn.BatchNorm2d(out_channels, momentum=0.01, eps=0.001)

        self.last = nn.Conv2d(out_channels, out_channels, kernel_size=(1, 1), padding=(0, 0), bias=False)
        self.bn_last = nn.BatchNorm2d(out_channels, momentum=0.01, eps=0.001)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x_3 = self.relu(self.bn_m_3(self.m_3(x)))
        x_3 = self.relu(self.bn_t_3(self.t_3(x_3)))
        x_5 = self.relu(self.bn_m_5(self.m_5(x)))
        x_5 = self.relu(self.bn_t_5(self.t_5(x_5)))
        x = self.relu(self.bn_last(self.last(x_3 + x_5)))
        return x


class VisualBlock(nn.Module):
    def __init__(self, in_channels: int, out_channels: int, is_down: bool = False) -> None:
        super().__init__()
        self.relu = nn.ReLU()
        stride = (1, 2, 2) if is_down else (1, 1, 1)
        self.s_3 = nn.Conv3d(
            in_channels, out_channels, kernel_size=(1, 3, 3), stride=stride, padding=(0, 1, 1), bias=False
        )
        self.bn_s_3 = nn.BatchNorm3d(out_channels, momentum=0.01, eps=0.001)
        self.t_3 = nn.Conv3d(out_channels, out_channels, kernel_size=(3, 1, 1), padding=(1, 0, 0), bias=False)
        self.bn_t_3 = nn.BatchNorm3d(out_channels, momentum=0.01, eps=0.001)

        self.s_5 = nn.Conv3d(
            in_channels, out_channels, kernel_size=(1, 5, 5), stride=stride, padding=(0, 2, 2), bias=False
        )
        self.bn_s_5 = nn.BatchNorm3d(out_channels, momentum=0.01, eps=0.001)
        self.t_5 = nn.Conv3d(out_channels, out_channels, kernel_size=(5, 1, 1), padding=(2, 0, 0), bias=False)
        self.bn_t_5 = nn.BatchNorm3d(out_channels, momentum=0.01, eps=0.001)

        self.last = nn.Conv3d(out_channels, out_channels, kernel_size=(1, 1, 1), padding=(0, 0, 0), bias=False)
        self.bn_last = nn.BatchNorm3d(out_channels, momentum=0.01, eps=0.001)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x_3 = self.relu(self.bn_s_3(self.s_3(x)))
        x_3 = self.relu(self.bn_t_3(self.t_3(x_3)))
        x_5 = self.relu(self.bn_s_5(self.s_5(x)))
        x_5 = self.relu(self.bn_t_5(self.t_5(x_5)))
        x = self.relu(self.bn_last(self.last(x_3 + x_5)))
        return x


class VisualEncoder(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.block1 = VisualBlock(1, 32, is_down=True)
        self.pool1 = nn.MaxPool3d(kernel_size=(1, 3, 3), stride=(1, 2, 2), padding=(0, 1, 1))
        self.block2 = VisualBlock(32, 64)
        self.pool2 = nn.MaxPool3d(kernel_size=(1, 3, 3), stride=(1, 2, 2), padding=(0, 1, 1))
        self.block3 = VisualBlock(64, 128)
        self.maxpool = nn.AdaptiveMaxPool2d((1, 1))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.pool1(self.block1(x))
        x = self.pool2(self.block2(x))
        x = self.block3(x)
        x = x.transpose(1, 2)
        b, t, c, w, h = x.shape
        x = self.maxpool(x.reshape(b * t, c, w, h))
        return x.view(b, t, c)


class AudioEncoder(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.block1 = AudioBlock(1, 32)
        self.pool1 = nn.MaxPool3d(kernel_size=(1, 1, 3), stride=(1, 1, 2), padding=(0, 0, 1))
        self.block2 = AudioBlock(32, 64)
        self.pool2 = nn.MaxPool3d(kernel_size=(1, 1, 3), stride=(1, 1, 2), padding=(0, 0, 1))
        self.block3 = AudioBlock(64, 128)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.pool1(self.block1(x))
        x = self.pool2(self.block2(x))
        x = self.block3(x)
        x = torch.mean(x, dim=2, keepdim=True)
        return x.squeeze(2).transpose(1, 2)


class BGRU(nn.Module):
    def __init__(self, channel: int) -> None:
        super().__init__()
        self.gru_forward = nn.GRU(channel, channel, num_layers=1, bidirectional=False, bias=True, batch_first=True)
        self.gru_backward = nn.GRU(channel, channel, num_layers=1, bidirectional=False, bias=True, batch_first=True)
        self.gelu = nn.GELU()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x, _ = self.gru_forward(x)
        x = self.gelu(x)
        x = torch.flip(x, dims=[1])
        x, _ = self.gru_backward(x)
        x = torch.flip(x, dims=[1])
        return self.gelu(x)


class ASDModel(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.visualEncoder = VisualEncoder()
        self.audioEncoder = AudioEncoder()
        self.GRU = BGRU(128)

    def forward_visual_frontend(self, x: torch.Tensor) -> torch.Tensor:
        b, t, w, h = x.shape
        x = x.view(b, 1, t, w, h)
        x = (x / 255.0 - 0.4161) / 0.1688
        return self.visualEncoder(x)

    def forward_audio_frontend(self, x: torch.Tensor) -> torch.Tensor:
        return self.audioEncoder(x.unsqueeze(1).transpose(2, 3))

    def forward_audio_visual_backend(self, x1: torch.Tensor, x2: torch.Tensor) -> torch.Tensor:
        x = self.GRU(x1 + x2)
        return torch.reshape(x, (-1, 128))


class LossAVHead(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.FC = nn.Linear(128, 2)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.FC(x.squeeze(1))
        return x[:, 1]


class LightASD(nn.Module):
    """Inference wrapper matching Junhua-Liao/Light-ASD checkpoint keys."""

    def __init__(self) -> None:
        super().__init__()
        self.model = ASDModel()
        self.lossAV = LossAVHead()
        self.lossV = LossAVHead()

    @torch.inference_mode()
    def predict_scores(self, audio_mfcc: np.ndarray, face_gray: np.ndarray, device: torch.device) -> np.ndarray:
        """Run Light-ASD on (4*T, 13) MFCC and (T, 112, 112) uint8 grayscale faces.

        Returns float32 array of shape (T,) containing per-frame speaker logits.
        """
        t_frames = min(len(face_gray), len(audio_mfcc) // 4)
        if t_frames <= 0:
            return np.zeros(0, dtype=np.float32)

        a_arr = audio_mfcc[: t_frames * 4].astype(np.float32, copy=False)
        v_arr = face_gray[:t_frames].astype(np.float32, copy=False)

        in_a = torch.from_numpy(a_arr).unsqueeze(0).to(device)
        in_v = torch.from_numpy(v_arr).unsqueeze(0).to(device)

        emb_a = self.model.forward_audio_frontend(in_a)
        emb_v = self.model.forward_visual_frontend(in_v)
        # Align sequence lengths in case of rounding
        min_t = min(emb_a.shape[1], emb_v.shape[1])
        out = self.model.forward_audio_visual_backend(emb_a[:, :min_t], emb_v[:, :min_t])
        logits = self.lossAV(out)
        return logits.detach().cpu().numpy().astype(np.float32, copy=False)


def select_torch_device() -> torch.device:
    """Select CUDA, Apple Silicon MPS, or CPU automatically."""
    if torch.cuda.is_available():
        return torch.device("cuda")
    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def ensure_light_asd_weights(models_dir: Path, assets: Path | None = None) -> Path | None:
    """Locate pretrained Light-ASD weights in assets or models_dir, downloading once if needed."""
    from vvc.core.assets import ensure_light_asd_model

    return ensure_light_asd_model(models_dir=models_dir, assets=assets)


def load_light_asd_model(weight_path: Path, device: torch.device) -> LightASD:
    """Instantiate LightASD and load pretrained checkpoint onto device."""
    net = LightASD()
    try:
        loaded: dict[str, Any] = torch.load(weight_path, map_location="cpu", weights_only=True)
    except Exception:
        loaded = torch.load(weight_path, map_location="cpu", weights_only=False)

    self_state = net.state_dict()
    for name, param in loaded.items():
        key = name.replace("module.", "") if name not in self_state else name
        if key in self_state and self_state[key].shape == param.shape:
            self_state[key].copy_(param)

    net.to(device)
    net.eval()
    return net


# --------------------------------------------------------------------------- #
# Pure-NumPy/SciPy 13-dim MFCC (matches python_speech_features at 16 kHz)
# --------------------------------------------------------------------------- #
def _hz_to_mel(hz: np.ndarray | float) -> np.ndarray | float:
    return 2595.0 * np.log10(1.0 + np.asarray(hz) / 700.0)


def _mel_to_hz(mel: np.ndarray | float) -> np.ndarray | float:
    return 700.0 * (10.0 ** (np.asarray(mel) / 2595.0) - 1.0)


def extract_mfcc_13(samples: np.ndarray, sr: int = 16000) -> np.ndarray:
    """Compute (N_frames, 13) MFCCs at 100 Hz (winlen=25ms, winstep=10ms) for Light-ASD."""
    if samples.size == 0:
        return np.zeros((0, 13), dtype=np.float32)

    sig = samples.astype(np.float64, copy=False)
    # Scale float [-1, 1] waveforms to int16 range expected by python_speech_features
    if np.max(np.abs(sig)) <= 1.5:
        sig = sig * 32768.0

    # Pre-emphasis (0.97)
    emph = np.empty_like(sig)
    emph[0] = sig[0]
    emph[1:] = sig[1:] - 0.97 * sig[:-1]

    win_len = int(round(0.025 * sr))  # 400
    step_len = int(round(0.010 * sr))  # 160
    n_fft = 512
    n_filt = 26
    num_cep = 13

    if emph.size <= win_len:
        pad = np.zeros(win_len, dtype=np.float64)
        pad[: emph.size] = emph
        frames = pad[None, :]
    else:
        n_frames = 1 + int(np.ceil((emph.size - win_len) / step_len))
        pad_len = (n_frames - 1) * step_len + win_len
        padded = np.zeros(pad_len, dtype=np.float64)
        padded[: emph.size] = emph
        strides = (padded.strides[0] * step_len, padded.strides[0])
        frames = np.lib.stride_tricks.as_strided(padded, shape=(n_frames, win_len), strides=strides).copy()

    mag = np.abs(np.fft.rfft(frames, n=n_fft))
    pow_spec = (1.0 / n_fft) * (mag ** 2)

    # Filterbank
    low_mel = float(_hz_to_mel(0.0))
    high_mel = float(_hz_to_mel(sr / 2.0))
    mel_pts = np.linspace(low_mel, high_mel, n_filt + 2)
    hz_pts = _mel_to_hz(mel_pts)
    bins = np.floor((n_fft + 1) * hz_pts / sr).astype(int)

    fbank = np.zeros((n_filt, n_fft // 2 + 1), dtype=np.float64)
    for j in range(n_filt):
        for i in range(bins[j], bins[j + 1]):
            fbank[j, i] = (i - bins[j]) / max(1, bins[j + 1] - bins[j])
        for i in range(bins[j + 1], bins[j + 2]):
            fbank[j, i] = (bins[j + 2] - i) / max(1, bins[j + 2] - bins[j + 1])

    feat = np.dot(pow_spec, fbank.T)
    feat = np.where(feat == 0.0, np.finfo(float).eps, feat)
    log_feat = np.log(feat)

    mfcc = scipy.fftpack.dct(log_feat, type=2, axis=1, norm="ortho")[:, :num_cep]
    # Sinusoidal liftering (cep_lifter=22)
    n_idx = np.arange(num_cep)
    lift = 1.0 + (22.0 / 2.0) * np.sin(np.pi * n_idx / 22.0)
    mfcc *= lift
    # Energy replacement on c0
    energy = np.sum(pow_spec, axis=1)
    energy = np.where(energy == 0.0, np.finfo(float).eps, energy)
    mfcc[:, 0] = np.log(energy)

    return mfcc.astype(np.float32)
