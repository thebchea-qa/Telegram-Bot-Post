export interface MessageTemplate {
  id: string;
  name: string;
  text: string;
}

export type MediaKind = 'photo' | 'document';
export type Attachment = { file: File; kind: MediaKind };
export type Draft = { message: string; attachment?: Attachment };

export interface Chat {
  id: string;
  title: string;
  type: string;
  rights: string[];
}

export interface Post {
  id: string;
  time: number;
  chat: string;
  title: string;
  message: string;
  filename?: string;
  status: 'Unknown' | 'Sent' | 'Rejected';
  detail: string;
}
