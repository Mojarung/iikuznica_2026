import {
  ArrowUp, AudioLines, CalendarDays, Camera, Check, ChevronDown, ChevronRight, Image,
  Mic, PanelLeft, PanelLeftClose, PanelLeftOpen, PanelRight, Paperclip, Search, Square, SquarePen, Wrench, X,
} from "lucide-react";

const icons = {
  attachment: Paperclip,
  audio: AudioLines,
  calendar: CalendarDays,
  camera: Camera,
  check: Check,
  close: X,
  compose: SquarePen,
  down: ChevronDown,
  history: PanelLeft,
  historyClose: PanelLeftClose,
  historyOpen: PanelLeftOpen,
  mic: Mic,
  photo: Image,
  result: PanelRight,
  right: ChevronRight,
  search: Search,
  send: ArrowUp,
  stop: Square,
  wrench: Wrench,
};

export function Icon({ name }: { name: keyof typeof icons }) {
  const Glyph = icons[name];
  return <Glyph className="ui-icon" aria-hidden="true" focusable="false" size={18} strokeWidth={1.6} />;
}
