export type EfficacyLabel = 'Positive' | 'Negative';

export type KgStatus = 'Supported' | 'Contradicted' | 'Unverifiable';

export type AuditStatus =
  | 'Kept'
  | 'Non-AD'
  | 'Retracted'
  | 'Non-Drug/Toxin'
  | 'Duplicate'
  | 'Label Conflict';

export type HumanStatus = 'True' | 'False' | 'Unclear' | 'Pending';

export type FailureCategory =
  | 'None'
  | 'Hallucination Caught by KG'
  | 'KG-True but Failed In Vivo'
  | 'KG Incomplete';

export interface DatasetStats {
  raw_rows: number;
  corrupted_rows_removed: number;
  clean_primekg_mapped_pairs: number;
  tier2_balanced_pairs?: number;
  primekg_mislabeled_ddi_edges: number;
  memorization_probe_rate: number;
}

export interface ArmMetric {
  arm: string;
  balanced_acc: number;
  mcc: number;
  auroc: number;
  auprc: number;
}

export interface SummaryMetrics {
  is_mock: boolean;
  dataset_stats: DatasetStats;
  arms: ArmMetric[];
  arms_tier1?: ArmMetric[];
  arms_tier2?: ArmMetric[];
}

export interface SubgraphNode {
  id: string;
  type: 'drug' | 'target' | 'ad_gene';
}

export interface SubgraphEdge {
  source: string;
  target: string;
  relation: string;
}

export interface AgentClaim {
  claim_id: string;
  subject: string;
  relation: string;
  object: string;
  kg_status: KgStatus;
  kg_evidence: string;
  rag_status?: 'Supported' | 'Refuted' | 'Contradicted' | 'Unsupported';
  rag_pmid?: string;
  rag_source?: string;
  rag_evidence?: string;
}

export interface AgentVerdict {
  label: EfficacyLabel;
  confidence: number;
  p_positive?: number;
  p_positive_passes?: number[];
  rationale: string;
}

export interface PairEvaluation {
  pair_id: string;
  drug_a: string;
  drug_b: string;
  ground_truth: EfficacyLabel;
  pmid: string;
  pair_source?: string;
  benchmark_tier?: 'Tier 1' | 'Tier 2';
  memorization_recalled: boolean;
  ddi_flag: {
    has_primekg_ddi_edge: boolean;
    warning_text: string;
  };
  network_metrics: {
    proximity_z_a: number;
    proximity_z_b: number;
    separation_sab: number;
    shortest_path_length: number;
  };
  subgraph: {
    nodes: SubgraphNode[];
    edges: SubgraphEdge[];
  };
  advocate_claims: AgentClaim[];
  skeptic_claims: AgentClaim[];
  verdicts: {
    llm_only: AgentVerdict;
    llm_kg_verified: AgentVerdict;
  };
}

export interface AuditDatasetRow {
  row_id: number;
  drug_a: string;
  drug_b: string;
  original_label: EfficacyLabel;
  pmid: string;
  audit_status: AuditStatus;
  mapped_in_primekg: boolean;
  reviewer_note: string;
}

export interface HumanClaimAuditRow {
  claim_id: string;
  pair_id: string;
  agent_role: 'Advocate' | 'Skeptic';
  triple_text: string;
  kg_status: KgStatus;
  human_status: HumanStatus;
  evidence_url: string;
  failure_category: FailureCategory;
  reviewer_name: string;
}

export interface NullDistributionPoint {
  pair_id: string;
  label: string;
  ground_truth: EfficacyLabel;
  raw_shortest_path: number;
  proximity_z: number;
  separation_sab: number;
  significant: boolean;
}

export interface NullPathSummaryBin {
  path_length: number;
  positive_count: number;
  negative_count: number;
  random_null_count: number;
}

export interface NullDistributionData {
  is_mock: boolean;
  significance_threshold_z: number;
  raw_path_summary: NullPathSummaryBin[];
  pairs: NullDistributionPoint[];
}

export interface ProjectDataBundle {
  summaryMetrics: SummaryMetrics;
  auditDataset: AuditDatasetRow[];
  pairEvaluations: PairEvaluation[];
  humanClaimAudit: HumanClaimAuditRow[];
  nullDistribution: NullDistributionData;
}
