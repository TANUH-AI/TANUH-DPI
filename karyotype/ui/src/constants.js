export const CLASSES = Array.from({ length: 22 }, (_, i) => String(i + 1)).concat(['X', 'Y']);
export const EXT_OK = /\.(jpe?g|png|bmp|tiff?)$/i;
export const STAGES = ['detection', 'segmentation', 'classification', 'morphology', 'pairing', 'karyogram', 'abnormality'];
export const STAGE_LABEL = { detection: 'Detection (bounding boxes)', segmentation: 'Masks', classification: 'Classification',
  morphology: 'Morphology / centromere', pairing: 'Pairing', karyogram: 'Karyogram', abnormality: 'Abnormality candidates' };
export const MODE_LABEL = { trained: 'trained model', pretrained: 'pretrained model (not fine-tuned here)',
  heuristic: 'heuristic (rule-based)', demo: 'demo placeholder (not a model)', skipped: 'skipped' };
export const MASK_SRC = {
  'sam2': ['SAM2 (AI pseudo-label)', 'AI-generated instance mask (pseudo-label model)'],
  'yolo-seg': ['Trained mask model', 'instance mask from the trained mask model'],
  'box-threshold': ['Box threshold', 'box-constrained threshold mask (not instance segmentation)'],
};
export const CEN_NOTE = 'estimated, not validated against expert ground truth';
export const QC_LABEL = { n_detected: 'Objects detected', n_active: 'Included in count', n_excluded: 'Excluded by reviewer',
  n_masks_ok: 'Masks OK', n_masks_low_quality: 'Masks low quality', n_centromere_estimated: 'Centromere estimated',
  n_centromere_uncertain: 'Centromere uncertain', n_centromere_unmeasurable: 'Centromere unmeasurable',
  mean_class_conf: 'Mean class confidence', n_pairs: 'Pairs', n_pairs_ambiguous: 'Ambiguous pairs',
  n_human_verified: 'Human verified', n_manual_labels: 'Manual labels', n_deleted: 'Excluded by reviewer',
  n_masks_rejected: 'Masks rejected', n_low_class_conf: 'Low class confidence', n_ambiguous_pairs: 'Ambiguous pairs',
  n_unpaired: 'Unpaired', n_extra: 'Extra copies', n_manual_corrections: 'Manual corrections' };
export const FINDING_KIND = { numerical: 'numerical', sex_chromosome: 'sex chromosomes',
  structural_candidate: 'structural (weak candidate)', count: 'total count' };
