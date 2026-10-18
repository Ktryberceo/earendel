// Deliberately broken: sign extension only for 8- and 16-bit signals, so negative 12/14-bit values come out large and positive.
'use strict';
// Decodes candump -l logs (stdin) into physical signal values (JSON lines on stdout).

const DATABASE = [
  { id: '0C4', extended: false, name: 'EngineData', length: 8, signals: [
    ['EngineSpeed', 0, 16, 'intel', false, 0.125, 0, 'rpm'],
    ['CoolantTemp', 16, 8, 'intel', false, 1, -40, 'degC'],
    ['ThrottlePos', 24, 10, 'intel', false, 0.1, 0, '%'],
    ['Torque', 34, 12, 'intel', true, 0.5, 0, 'Nm'],
    ['EngineRunning', 46, 1, 'intel', false, 1, 0, ''],
  ] },
  { id: '1A0', extended: false, name: 'WheelSpeeds', length: 8, signals: [
    ['WheelFL', 7, 16, 'motorola', false, 0.01, 0, 'km/h'],
    ['WheelFR', 23, 16, 'motorola', false, 0.01, 0, 'km/h'],
    ['SteeringAngle', 39, 14, 'motorola', true, 0.1, 0, 'deg'],
    ['YawRate', 41, 12, 'motorola', true, 0.05, 0, 'deg/s'],
    ['BrakePressure', 61, 6, 'motorola', false, 2, 0, 'bar'],
  ] },
  { id: '3E8', extended: false, name: 'Climate', length: 4, signals: [
    ['CabinTemp', 0, 10, 'intel', false, 0.1, -40, 'degC'],
    ['FanLevel', 10, 4, 'intel', false, 1, 0, ''],
    ['TargetTemp', 23, 8, 'motorola', false, 0.5, 10, 'degC'],
    ['OutsideTemp', 31, 8, 'motorola', true, 1, 0, 'degC'],
  ] },
  { id: '18FF50E5', extended: true, name: 'BatteryStatus', length: 8, signals: [
    ['PackVoltage', 0, 16, 'intel', false, 0.05, 0, 'V'],
    ['PackCurrent', 16, 16, 'intel', true, 0.1, 0, 'A'],
    ['SoC', 32, 8, 'intel', false, 0.5, 0, '%'],
    ['CellTempMax', 40, 8, 'intel', true, 1, 0, 'degC'],
    ['Charging', 48, 1, 'intel', false, 1, 0, ''],
    ['Mode', 49, 3, 'intel', false, 1, 0, ''],
    ['CellDelta', 52, 12, 'intel', false, 0.5, 0, 'mV'],
  ] },
];

const BY_KEY = new Map(DATABASE.map((m) => [`${m.extended ? 'x' : 's'}${parseInt(m.id, 16)}`, m]));
const LINE = /^\((\d+(?:\.\d+)?)\)\s+(\S+)\s+([0-9A-Fa-f]{3}|[0-9A-Fa-f]{8})#([0-9A-Fa-f]*|R)\s*$/;

function bit(bytes, n) {
  return (bytes[n >> 3] >> (n & 7)) & 1;
}

function extract(bytes, start, length, order) {
  let raw = 0;
  if (order === 'intel') {
    for (let i = length - 1; i >= 0; i--) raw = raw * 2 + bit(bytes, start + i);
  } else {
    let n = start;
    for (let i = 0; i < length; i++) {
      raw = raw * 2 + bit(bytes, n);
      n = n % 8 === 0 ? n + 15 : n - 1;
    }
  }
  return raw;
}

function decodeLine(line) {
  const match = LINE.exec(line.trim());
  if (!match) return null;
  const [, time, , idText, dataText] = match;
  if (dataText === 'R' || dataText.length % 2 !== 0 || dataText.length > 16) return null;
  const extended = idText.length === 8;
  const message = BY_KEY.get(`${extended ? 'x' : 's'}${parseInt(idText, 16)}`);
  if (!message) return null;
  const bytes = [];
  for (let i = 0; i < dataText.length; i += 2) bytes.push(parseInt(dataText.slice(i, i + 2), 16));
  if (bytes.length < message.length) return null;
  const signals = {};
  for (const [name, start, length, order, signed, scale, offset, unit] of message.signals) {
    let raw = extract(bytes, start, length, order);
    if (signed && (length === 8 || length === 16) && raw >= 2 ** (length - 1)) raw -= 2 ** length;
    signals[name] = { value: raw * scale + offset, unit };
  }
  return { time: Number(time), id: idText, name: message.name, signals };
}

function main() {
  const chunks = [];
  process.stdin.on('data', (chunk) => chunks.push(chunk));
  process.stdin.on('end', () => {
    const out = [];
    for (const line of Buffer.concat(chunks).toString('utf8').split('\n')) {
      const decoded = decodeLine(line);
      if (decoded) out.push(JSON.stringify(decoded));
    }
    process.stdout.write(out.length ? out.join('\n') + '\n' : '');
  });
}

if (require.main === module) main();
module.exports = { decodeLine, extract };
