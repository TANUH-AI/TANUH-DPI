"""The 4-class multimodal model (EfficientNet-B2 image encoder + clinical MLP + fusion head).

Architecture and class order come from train_4view_anthrovision_multiclass.py. The 13 clinical columns are the
training script's candidate columns minus 'Gender' (strings, dropped by the script). Each is z-scored with the mean
and std of the training CSV; those 26 numbers live in clinical_stats.json (no child-level data is needed at run time).
"""
import json
import os

import timm
import torch
import torchvision.transforms as transforms

import weights

HERE = os.path.dirname(os.path.abspath(__file__))
STATS = os.path.join(HERE, "clinical_stats.json")

CLASS_NAMES = ["Healthy", "Underweight", "Stunted", "Stunted and Underweight"]
CLINICAL_COLS = [
    "Height", "Weight", "MUAC", "HC", "Age", "BMI", "BMIz_who", "wfa_zscore",
    "hfa_zscore", "target_bmi", "target_bmizscore", "wasting_underweight", "stunting",
]
WEIGHTS_NAME = "best_multiclass_4view_anthrovision.pth"

transform = transforms.Compose([
    transforms.Resize((288, 288)),
    transforms.ToTensor(),
    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
])


class MultiModalNet(torch.nn.Module):
    def __init__(self, clinical_dim=13, num_classes=4):
        super().__init__()
        self.backbone = timm.create_model("efficientnet_b2", pretrained=False, num_classes=256)
        self.image_fc = torch.nn.Sequential(torch.nn.Linear(256, 128), torch.nn.ReLU(), torch.nn.Dropout(0.3))
        self.clinical_net = torch.nn.Sequential(
            torch.nn.Linear(clinical_dim, 128), torch.nn.ReLU(), torch.nn.Dropout(0.3), torch.nn.Linear(128, 128))
        self.fusion = torch.nn.Sequential(
            torch.nn.Linear(256, 64), torch.nn.ReLU(), torch.nn.Dropout(0.2), torch.nn.Linear(64, num_classes))

    def forward(self, imgs, clinical):
        """imgs: (B,V,3,H,W) with any V>=1; the per-view features are mean-pooled."""
        B, V, C, H, W = imgs.shape
        feats = self.backbone(imgs.reshape(B * V, C, H, W)).reshape(B, V, 256).mean(1)
        return self.fusion(torch.cat([self.image_fc(feats), self.clinical_net(clinical)], 1))


def weights_path() -> str:
    return str(weights.MODELS / WEIGHTS_NAME)


def load_model():
    """Verify (and, if configured, download) the weights, then load them as plain tensors only (weights_only=True:
    nothing in the file can run code)."""
    weights.ensure()
    model = MultiModalNet(len(CLINICAL_COLS), len(CLASS_NAMES))
    model.load_state_dict(torch.load(weights_path(), map_location="cpu", weights_only=True))
    return model.eval()


def clinical_stats():
    """(mean, std) per clinical column, as the training script computed them (std gets the same +1e-8)."""
    with open(STATS, encoding="utf-8") as f:
        d = json.load(f)
    return d["mean"], {k: v + 1e-8 for k, v in d["std"].items()}


def normalise(raw: dict, stats) -> torch.Tensor:
    mean, std = stats
    return torch.tensor([[(float(raw[c]) - mean[c]) / std[c] for c in CLINICAL_COLS]], dtype=torch.float32)


def predict(model, pil_images, clinical=None):
    """Return the 4 class probabilities. clinical=None -> zeros (= the training mean), as the cloud app does."""
    batch = torch.stack([transform(im.convert("RGB")) for im in pil_images]).unsqueeze(0)
    if clinical is None:
        clinical = torch.zeros(1, len(CLINICAL_COLS))
    with torch.no_grad():
        return torch.softmax(model(batch, clinical), 1)[0].numpy()
