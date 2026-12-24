export interface Call {
  id: string;
  filename: string;
  language: string;
  duration: number;
  status: string;
  created_at: string;
}

export interface TranscriptSegment {
  speaker: string;
  text: string;
  start_time: number;
  end_time: number;
}

export interface Objection {
  text: string;
  severity?: string;
  timestamp?: number | null;
  speaker?: string | null;
  grounded?: boolean;
}

export interface ActionItem {
  text: string;
  priority?: string;
  timestamp?: number | null;
  speaker?: string | null;
  grounded?: boolean;
}

export interface CallScore {
  total: number;
  breakdown?: Record<string, number>;
}

export interface SpeakerMetrics {
  talk_share: number;
  words_per_minute: number;
  questions: number;
  longest_monologue_sec: number;
}

export interface ConversationMetrics {
  speakers?: Record<string, SpeakerMetrics>;
  speaker_turns?: number;
  objection_heatmap?: number[];
}

export interface Insights {
  call_score?: CallScore;
  objections?: Objection[];
  action_items?: ActionItem[];
  sentiment_timeline?: SentimentPoint[];
  summary?: string;
  key_topics?: string[];
  metrics?: ConversationMetrics;
  analysis_source?: string | null;
  diarization?: string | null;
}

export interface SentimentPoint {
  timestamp: string | number;
  score: number;
  label?: string;
}

export interface QAResponse {
  answer: string;
  sources?: string[];
  citations?: { chunk_id: string; quote: string; speaker?: string | null; start_time: number; end_time: number }[];
  grounding_status?: "source_matched" | "no_matched_sources" | "unverified_format";
  rejected_citations?: number;
  model?: string | null;
}

export type ConnectionStatus = "connecting" | "connected" | "reconnecting" | "closed" | "completed" | "failed";

export interface StreamEvent {
  type: string;
  seq?: number;
  progress?: number;
  is_partial?: boolean;
  segment?: TranscriptSegment;
  segments?: TranscriptSegment[];
  message?: string;
  replayed?: boolean;
  retryable?: boolean;
  stage?: string;
  segment_index?: number;
  word?: string;
}
