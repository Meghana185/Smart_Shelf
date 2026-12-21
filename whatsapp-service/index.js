/**
 * Smart Shelf — WhatsApp Service (Baileys Lightweight Node.js Implementation)
 * Zero Chromium / Zero Puppeteer required — Works instantly on all Cloud platforms.
 */

import makeWASocket, {
    useMultiFileAuthState,
    DisconnectReason,
    fetchLatestBaileysVersion,
} from '@whiskeysockets/baileys';
import express from 'express';
import QRCode from 'qrcode';
import qrcodeTerminal from 'qrcode-terminal';
import pino from 'pino';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import pg from 'pg';

const { Pool } = pg;
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const PORT = process.env.PORT || 3001;
const AUTH_DIR = process.env.WWEBJS_AUTH_PATH || path.join(__dirname, 'baileys_auth');
const DATABASE_URL = process.env.DATABASE_URL;

const app = express();
app.use(express.json());

let sock = null;
let isReady = false;
let currentQRDataUrl = null;
let lastSendError = null;
let dbPool = null;

if (DATABASE_URL) {
    dbPool = new Pool({
        connectionString: DATABASE_URL,
        ssl: DATABASE_URL.includes('localhost') ? false : { rejectUnauthorized: false }
    });
}

// Ensure auth folder and restore from database if available
async function initDbAuth() {
    if (!fs.existsSync(AUTH_DIR)) {
        fs.mkdirSync(AUTH_DIR, { recursive: true });
    }

    if (!dbPool) return;

    try {
        await dbPool.query(`
            CREATE TABLE IF NOT EXISTS whatsapp_session_auth (
                key VARCHAR(255) PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        `);
        console.log('[PostgreSQL] WhatsApp session storage table ready.');

        const res = await dbPool.query('SELECT key, value FROM whatsapp_session_auth');
        if (res.rows.length > 0) {
            for (const row of res.rows) {
                const filePath = path.join(AUTH_DIR, row.key);
                fs.writeFileSync(filePath, row.value, 'utf-8');
            }
            console.log(`[PostgreSQL] Restored ${res.rows.length} session credential files from PostgreSQL database!`);
        }
    } catch (err) {
        console.error('[PostgreSQL] Session init/restore notice:', err.message);
    }
}

async function syncAuthToDb() {
    if (!dbPool || !fs.existsSync(AUTH_DIR)) return;
    try {
        const files = fs.readdirSync(AUTH_DIR);
        for (const file of files) {
            const filePath = path.join(AUTH_DIR, file);
            if (fs.statSync(filePath).isFile()) {
                const content = fs.readFileSync(filePath, 'utf-8');
                await dbPool.query(`
                    INSERT INTO whatsapp_session_auth (key, value, updated_at)
                    VALUES ($1, $2, CURRENT_TIMESTAMP)
                    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = CURRENT_TIMESTAMP;
                `, [file, content]);
            }
        }
    } catch (err) {
        console.error('[PostgreSQL] Sync session credentials notice:', err.message);
    }
}

async function clearDbAuth() {
    if (!dbPool) return;
    try {
        await dbPool.query('DELETE FROM whatsapp_session_auth');
        console.log('[PostgreSQL] WhatsApp session credentials cleared from database.');
    } catch (err) {
        console.error('[PostgreSQL] Clear session credentials notice:', err.message);
    }
}

async function startBaileys() {
    await initDbAuth();

    try {
        const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
        let socketConfig = {
            auth: state,
            logger: pino({ level: 'silent' }),
            markOnlineOnConnect: false,
        };
        try {
            const { version } = await fetchLatestBaileysVersion();
            socketConfig.version = version;
            console.log(`[WhatsApp] Using WA Web version: ${version.join('.')}`);
        } catch (vErr) {
            console.warn('[WhatsApp] Could not fetch latest WA version, using built-in default:', vErr.message);
        }

        sock = makeWASocket(socketConfig);

        sock.ev.on('creds.update', async () => {
            await saveCreds();
            await syncAuthToDb();
        });

        sock.ev.on('connection.update', async (update) => {
            const { connection, lastDisconnect, qr } = update;

            if (qr) {
                console.log('\n==================================================');
                console.log('  📱 NEW WHATSAPP QR CODE GENERATED!');
                console.log('  Open http://localhost:3001/qr in your browser to scan!');
                console.log('==================================================\n');
                qrcodeTerminal.generate(qr, { small: true });

                try {
                    currentQRDataUrl = await QRCode.toDataURL(qr, { margin: 2, scale: 8 });
                } catch (err) {
                    console.error('[WhatsApp] Failed to generate QR data URL:', err);
                }
            }

            if (connection === 'open') {
                isReady = true;
                currentQRDataUrl = null;
                await syncAuthToDb();
                console.log('\n✅ WhatsApp client successfully authenticated & ready!');
                console.log('Service listening for messaging requests on port', PORT);
            }

            if (connection === 'close') {
                isReady = false;
                const statusCode = lastDisconnect?.error?.output?.statusCode;
                const shouldReconnect = statusCode !== DisconnectReason.loggedOut;
                console.log(`[WhatsApp] Connection closed. Reason code: ${statusCode}. Reconnecting: ${shouldReconnect}`);

                if (shouldReconnect) {
                    setTimeout(startBaileys, 3000);
                } else {
                    console.log('[WhatsApp] Logged out. Clearing credentials to allow new QR scan...');
                    await clearDbAuth();
                    if (fs.existsSync(AUTH_DIR)) {
                        fs.rmSync(AUTH_DIR, { recursive: true, force: true });
                    }
                    setTimeout(startBaileys, 3000);
                }
            }
        });
    } catch (err) {
        console.error('[WhatsApp] Failed to start Baileys:', err);
        setTimeout(startBaileys, 5000);
    }
}


function formatPhoneJid(rawPhone) {
    let clean = rawPhone.replace(/\D/g, '');
    if (clean.length === 10) {
        clean = '91' + clean;
    }
    return `${clean}@s.whatsapp.net`;
}

// GET /qr - Render clean HTML QR Code page
app.get('/qr', (req, res) => {
    if (isReady) {
        return res.send(`
        <body style="font-family: system-ui, sans-serif; background: #0f172a; color: #22c55e; display: flex; align-items: center; justify-content: center; height: 100vh; margin:0;">
            <div style="text-align: center; background: #1e293b; padding: 2.5rem; border-radius: 1.5rem; border: 1px solid #334155; max-width: 400px;">
                <h2 style="margin-top:0;">✅ WhatsApp Linked & Ready!</h2>
                <p style="color: #94a3b8; font-size: 0.95rem;">Smart Shelf automated messaging is active.</p>
                <div style="background: #064e3b; color: #34d399; padding: 8px 16px; border-radius: 9999px; font-weight: bold; display: inline-block; margin-top: 0.5rem; font-size: 0.85rem;">
                    Status: Connected
                </div>
            </div>
        </body>`);
    }

    if (!currentQRDataUrl) {
        return res.send(`
        <body style="font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; display: flex; align-items: center; justify-content: center; height: 100vh; margin:0;">
            <div style="text-align: center; background: #1e293b; padding: 2.5rem; border-radius: 1.5rem; border: 1px solid #334155; max-width: 400px;">
                <h2 style="margin-top:0; color: #38bdf8;">⌛ Generating QR Code...</h2>
                <p style="color: #94a3b8; font-size: 0.95rem;">Initializing WhatsApp service. Page reloads automatically in 3s.</p>
                <script>setTimeout(() => location.reload(), 3000);</script>
            </div>
        </body>`);
    }

    res.send(`
<!DOCTYPE html>
<html>
<head>
    <title>Smart Shelf — Scan WhatsApp QR</title>
    <meta http-equiv="refresh" content="12">
    <style>
        body { font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #f8fafc; display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 100vh; margin: 0; }
        .card { background: #1e293b; padding: 2rem; border-radius: 1.5rem; box-shadow: 0 25px 50px -12px rgba(0,0,0,0.5); text-align: center; max-width: 420px; border: 1px solid #334155; }
        h1 { color: #22c55e; margin-top: 0; font-size: 1.5rem; }
        img { width: 280px; height: 280px; border-radius: 0.75rem; background: white; padding: 12px; }
        .instructions { text-align: left; font-size: 0.9rem; color: #94a3b8; margin-top: 1.25rem; line-height: 1.5; }
        .badge { background: #064e3b; color: #34d399; padding: 4px 14px; border-radius: 9999px; font-size: 0.8rem; font-weight: bold; }
    </style>
</head>
<body>
    <div class="card">
        <h1>🟢 Smart Shelf WhatsApp Link</h1>
        <span class="badge">Awaiting Scan...</span>
        <p style="margin: 1rem 0;">Scan with WhatsApp or WhatsApp Business:</p>
        <img src="${currentQRDataUrl}" alt="WhatsApp QR Code" />
        <div class="instructions">
            <strong>How to link WhatsApp:</strong><br/>
            1. Open WhatsApp / WhatsApp Business on phone.<br/>
            2. Tap <strong>⋮ Menu / Settings</strong> ➔ <strong>Linked Devices</strong>.<br/>
            3. Tap <strong>Link a Device</strong> and point camera at QR code above.
        </div>
    </div>
</body>
</html>`);
});

// POST /send-message
app.post('/send-message', async (req, res) => {
    const phone = req.body.phone_number || req.body.phone;
    const message = req.body.message;

    if (!phone || !message) {
        return res.status(400).json({ error: 'phone or phone_number and message are required' });
    }

    if (!isReady || !sock) {
        return res.status(503).json({ error: 'WhatsApp client is not ready. Please scan QR code first.' });
    }

    try {
        const cleanDigits = String(phone).replace(/\D/g, '');
        const normalizedPhone = cleanDigits.length === 10 ? '91' + cleanDigits : cleanDigits;
        let targetJid = `${normalizedPhone}@s.whatsapp.net`;

        // Resolve exact WhatsApp JID/LID before sending (prevents 400 bad-request on newer WA protocols)
        try {
            const lookup = await sock.onWhatsApp(normalizedPhone);
            if (Array.isArray(lookup) && lookup.length > 0 && lookup[0]?.exists && lookup[0]?.jid) {
                targetJid = lookup[0].jid;
            }
        } catch (lookupErr) {
            console.warn(`[WhatsApp] onWhatsApp lookup notice for ${normalizedPhone}:`, lookupErr.message);
        }

        await sock.sendMessage(targetJid, { text: message });
        lastSendError = null;
        console.log(`[WhatsApp] ✅ Sent message to ${phone} (${targetJid})`);
        return res.json({ success: true, jid: targetJid });
    } catch (err) {
        lastSendError = err.message;
        console.error(`[WhatsApp] ❌ Failed to send to ${phone}:`, err.message);
        return res.status(500).json({ success: false, error: err.message });
    }
});

// Health check endpoint with diagnostics
app.get('/health', async (req, res) => {
    let credsCount = 0;
    if (fs.existsSync(AUTH_DIR)) {
        try {
            credsCount = fs.readdirSync(AUTH_DIR).length;
        } catch (e) {}
    }

    let dbAuthCount = 0;
    if (dbPool) {
        try {
            const dbRes = await dbPool.query('SELECT count(*) FROM whatsapp_session_auth');
            dbAuthCount = parseInt(dbRes.rows[0].count, 10) || 0;
        } catch (e) {}
    }

    res.json({
        status: isReady ? 'ready' : 'waiting_for_qr',
        is_ready: isReady,
        postgres_connected: !!dbPool,
        db_saved_keys_count: dbAuthCount,
        disk_files_count: credsCount,
        last_send_error: lastSendError,
        baileys_v7: true
    });
});

app.listen(PORT, () => {
    console.log(`\n🚀 Smart Shelf WhatsApp Service starting on port ${PORT}`);
    console.log(`📱 QR Web Page available at: /qr\n`);
    startBaileys();
});

