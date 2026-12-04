import 'dotenv/config';
import express from 'express';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { GoogleGenAI } from '@google/genai';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const PORT = Number(process.env.PORT || 3000);
const TTS_MODEL = 'gemini-3.8-flash-lite-tts';
const ALLOWED_VOICES = new Set(['Kore', 'Puck', 'Charon', 'Fenrir', 'Zephyr']);

const MOOD_STYLE_PROMPTS: Record<string, string> = {
  calm: 'Warm, articulate Vietnamese science documentary narrator, calm and clear pacing',
  energetic: 'Engaging, bright Vietnamese nature documentary narrator, dynamic and crisp articulation',
  dramatic: 'Deep, cinematic Vietnamese wildlife documentary narrator, measured dramatic emphasis',
};

function sanitizeText(raw: unknown): string {
  if (typeof raw !== 'string') return '';
  return raw.replace(/\s+/g, ' ').trim();
}

async function startServer() {
  const app = express();
  app.use(express.json({ limit: '256kb' }));

  app.get('/api/tts/gemini/status', (_req, res) => {
    const serverConfigured = Boolean(process.env.GEMINI_API_KEY?.trim());
    res.json({
      configured: serverConfigured,
      model: TTS_MODEL,
      voices: Array.from(ALLOWED_VOICES),
    });
  });

  app.post('/api/tts/gemini', async (req, res) => {
    const text = sanitizeText(req.body?.text);
    const voiceRaw = typeof req.body?.voiceName === 'string' ? req.body.voiceName.trim() : 'Kore';
    const moodRaw = typeof req.body?.mood === 'string' ? req.body.mood.trim() : 'calm';

    if (!text) {
      res.status(400).json({ error: 'Thiếu nội dung văn bản cần tạo giọng đọc.' });
      return;
    }
    if (text.length > 800) {
      res.status(400).json({ error: 'Đoạn thuyết minh vượt quá giới hạn 800 ký tự cho mỗi lần gọi.' });
      return;
    }

    const voiceName = ALLOWED_VOICES.has(voiceRaw) ? voiceRaw : 'Kore';
    const style = MOOD_STYLE_PROMPTS[moodRaw] ?? MOOD_STYLE_PROMPTS.calm;

    // Prefer server-side GEMINI_API_KEY env var; optionally allow a local session header when env is absent
    const sessionKeyHeader = req.header('x-gemini-session-key')?.trim();
    const apiKey = process.env.GEMINI_API_KEY?.trim() || sessionKeyHeader || '';

    if (!apiKey) {
      res.status(503).json({
        error:
          'Chưa có khóa GEMINI_API_KEY trên máy chủ hoặc trong phiên cục bộ. Hãy thiết lập GEMINI_API_KEY hoặc dùng Giọng máy (SpeechSynthesis).',
      });
      return;
    }

    try {
      const ai = new GoogleGenAI({
        apiKey,
        httpOptions: {
          headers: {
            'User-Agent': 'aistudio-build',
          },
        },
      });

      const response = await ai.models.generateContent({
        model: TTS_MODEL,
        contents: [
          {
            role: 'user',
            parts: [
              {
                text,
                speechMetadata: {
                  style,
                },
              },
            ],
          },
        ],
        config: {
          responseModalities: ['AUDIO'],
          speechConfig: {
            voiceConfig: {
              prebuiltVoiceConfig: { voiceName },
            },
          },
        },
      });

      const inlineData = response.candidates?.[0]?.content?.parts?.[0]?.inlineData;
      const base64Audio = inlineData?.data;
      const mimeType = inlineData?.mimeType || 'audio/wav';

      if (!base64Audio) {
        res.status(502).json({
          error: 'Gemini TTS không trả về dữ liệu âm thanh hợp lệ. Vui lòng thử lại.',
        });
        return;
      }

      res.json({
        model: TTS_MODEL,
        voiceName,
        mimeType,
        sampleRate: 24000,
        audioBase64: base64Audio,
      });
    } catch (err) {
      const message =
        err instanceof Error ? err.message : 'Lỗi kết nối tới Gemini TTS API.';
      res.status(502).json({
        error: `Không thể tạo giọng AI (Gemini TTS): ${message}`,
      });
    }
  });

  if (process.env.NODE_ENV === 'production') {
    const distPath = path.resolve(__dirname, 'dist');
    if (fs.existsSync(distPath)) {
      app.use(express.static(distPath));
      app.get('*', (_req, res) => {
        res.sendFile(path.join(distPath, 'index.html'));
      });
    }
  } else {
    const { createServer: createViteServer } = await import('vite');
    const vite = await createViteServer({
      server: {
        middlewareMode: true,
        hmr: process.env.DISABLE_HMR !== 'true',
      },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  }

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`AutoDub Studio server listening on http://0.0.0.0:${PORT}`);
  });
}

void startServer();
