import {
  ArrowUp, Camera, Check, ChevronDown, ChevronRight, Image,
  Mic, Paperclip, Search, Square, SquarePen, X,
} from "lucide-react";

const icons = {
  attachment: Paperclip,
  camera: Camera,
  check: Check,
  close: X,
  compose: SquarePen,
  down: ChevronDown,
  mic: Mic,
  photo: Image,
  right: ChevronRight,
  search: Search,
  send: ArrowUp,
  stop: Square,
};

export function Icon({ name }: { name: keyof typeof icons }) {
  const Glyph = icons[name];
  return <Glyph className="ui-icon" aria-hidden="true" focusable="false" size={18} strokeWidth={1.6} />;
}
