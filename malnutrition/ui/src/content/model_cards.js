// Content of the Model Cards page. Facts come from the weights file, the training script and the project methodology document.
// Figures marked "internal check" are sanity checks, not validations.
const DATA = {
  updated: '13 December 2026',
  notice: {
    title: 'Please read before using this model',
    summary: 'This model screens children for malnutrition from multi-view photos and optional clinical measurements. It is a research prototype trained on one public dataset. It has not been validated by clinicians, on other populations or with other cameras, and it carries no regulatory clearance.',
    intended: ['Research and method development', 'Demonstrating a photo-based screening workflow', 'Generating candidates that a clinician then reviews'],
    not_intended: ['Diagnosing or ruling out malnutrition', 'Deciding treatment, referral or discharge on its own', 'Populations, cameras or poses unlike the training data'],
    review: 'Every result is a screening flag. Confirm with standard anthropometry (weight, height/length, MUAC) and clinical assessment.',
    ethics: [
      ['Consent and privacy', 'Photos of children are sensitive. Only use images collected with consent and approvals. This service keeps images in memory only and stores no file names.'],
      ['Bias', 'The model learned from one dataset. Performance can differ by age, skin tone, clothing, background and body shape; this has not been measured.'],
      ['Label leakage', 'The clinical inputs include flags derived from the same measurements that define the labels, so reported accuracy with those inputs mostly reflects the flags, not the photos.'],
      ['Harm of errors', 'A false "not flagged" can delay care and a false flag can cause worry or unnecessary referral. The model should not be used alone.'],
    ],
  },
  flow: [
    { step: 1, stage: 'Input', name: 'Four photos', note: 'front · right · left · back' },
    { step: 2, stage: 'Image encoder', name: 'EfficientNet-B2', note: 'each view, 288 px, mean pooled' },
    { step: 3, stage: 'Fusion', name: 'Image + clinical inputs', note: '13 optional measurements' },
    { step: 4, stage: 'Review', name: 'Clinician', note: 'flag is not a diagnosis' },
  ],
  cards: [
    {
      slug: 'v2', step: '1', stage: 'Four-class screening', status: 'Needs clinical inputs', tone: 'warn',
      name: '4-class model: images + clinical inputs',
      tagline: 'Predicts Healthy, Underweight, Stunted or Stunted and Underweight from photos and 13 optional measurements.',
      overview: [['Task', 'Four-class classification'], ['Input', '1 to 4 photos (288 × 288) and 13 clinical values (optional; zeros if absent)'], ['Output', 'Probabilities for the four classes'],
        ['Weights', 'best_multiclass_4view_anthrovision.pth, 33 MB, sha256 bdeb637d2887…'], ['Framework', 'PyTorch, timm 0.9.12, CPU inference']],
      use_cases: ['Research on multimodal malnutrition screening', 'Studying how much the photos add beyond measurements'],
      target_users: ['ML researchers', 'Study teams reviewing results with a clinician'],
      out_of_scope: ['Diagnosis', 'Photo-only deployment (weak)', 'Children outside the training population'],
      architecture: [['Image encoder', 'EfficientNet-B2 → 256-d per view, mean pooled → 128-d'], ['Clinical encoder', '13 inputs → 128 → 128'], ['Fusion', 'Concatenate (256) → 64 → 4 classes']],
      diagram: ['Photos (1–4)', 'EfficientNet-B2, mean pool', 'Fuse with clinical MLP', '4 class probabilities'],
      training: [['Data', 'AnthroVision CSV, 2,389 children: Healthy 1,659 · Underweight 380 · Stunted and Underweight 261 · Stunted 89'],
        ['Settings', 'AdamW lr 2e-5, weight decay 1e-2, batch 8, up to 60 epochs, early stopping on macro-F1, class-weighted cross-entropy'],
        ['Split', '80 / 20 stratified, random_state 42'], ['Clinical inputs', 'Height, Weight, MUAC, HC, Age, BMI, BMIz_who, wfa_zscore, hfa_zscore, target_bmi, target_bmizscore, wasting_underweight, stunting, z-scored with the CSV mean and std (Gender is dropped by the script)']],
      benchmarks: [
        { metric: 'Accuracy, with clinical inputs', value: '92%', measured_on: 'Internal check: 120 AnthroVision children, one non-standard photo each, mostly children likely seen in training. Not a validation' },
        { metric: 'Accuracy, clinical = zeros', value: '55%', measured_on: 'Same 120 children, majority-class rate is 50%. This is what the photos alone achieve' },
      ],
      features: ['Optional clinical inputs with a visible warning when absent', 'Per-view class probabilities', 'Handles 1–4 views'],
      limits: [['Depends on clinical inputs', 'Without them the output is near the majority-class rate'], ['Label leakage', 'wasting_underweight and stunting restate the labels; high accuracy with them says little about the photos'],
        ['Rare classes', 'Only 89 Stunted children in the training data'], ['Not validated', 'No clinician-verified external test set']],
    },
  ],
};
export default DATA;
