export const VIEWS = ['Front', 'Right', 'Left', 'Back'];
export const EXT_OK = /\.(jpe?g|png|bmp|webp)$/i;
export const STAGES = ['v2'];
export const STAGE_LABEL = { v2: '4-class model · images + clinical' };
export const MODE_LABEL = { trained: 'trained model', pretrained: 'pretrained model (not fine-tuned here)',
  heuristic: 'heuristic (rule-based)', demo: 'demo placeholder (not a model)', skipped: 'skipped' };
// The 13 clinical inputs of the model, in the order it was trained on: [key, label, unit]
export const CLIN = [
  ['Height', 'Height', 'cm'], ['Weight', 'Weight', 'kg'], ['MUAC', 'MUAC', 'cm'], ['HC', 'Head circumference', 'cm'],
  ['Age', 'Age', 'months'], ['BMI', 'BMI', 'kg/m²'], ['BMIz_who', 'BMI z-score (WHO)', 'z'], ['wfa_zscore', 'Weight-for-age z', 'z'],
  ['hfa_zscore', 'Height-for-age z', 'z'], ['target_bmi', 'Target BMI flag', '0 / 1'], ['target_bmizscore', 'Target BMI z flag', '0 / 1'],
  ['wasting_underweight', 'Wasting/underweight flag', '0 / 1'], ['stunting', 'Stunting flag', '0 / 1'],
];
// Measurements asked on the form; BMI is calculated, every other input is sent as the training average
export const CLIN_ASK = [['Height', 'Height', 'cm'], ['Weight', 'Weight', 'kg'], ['Age', 'Age', 'months'], ['MUAC', 'MUAC', 'cm'], ['HC', 'Head circumference', 'cm']];
