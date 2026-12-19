import React, { useState, useEffect } from "react";
import api, { getApiBaseUrl } from "../../api";
import axios from "axios";
import {
  X,
  ChevronRight,
  ChevronLeft,
  Megaphone,
  Bell,
  KeyRound,
  FileText,
  Image as ImageIcon,
  Video,
  FileSpreadsheet,
  MapPin,
  Bold,
  Italic,
  Strikethrough,
  Code,
  Smile,
  Plus,
  Trash2,
  ExternalLink,
  Phone,
  Copy,
  Layers,
  ShoppingBag,
  HelpCircle,
  Smartphone,
  CheckCircle2,
  Info,
  Upload,
  Link as LinkIcon,
  Crop as CropIcon
} from "lucide-react";
import ImageCropModal from "./ImageCropModal";
import { TEMPLATE_FIELD_OPTIONS } from "../../constants/fieldOptions";

export default function TemplateModal({
  isOpen,
  onClose,
  newTemplate,
  setNewTemplate,
  onSubmit
}) {
  if (!isOpen) return null;

  // Wizard state: 1 = Set up template, 2 = Edit template, 3 = Review & Submit
  const [step, setStep] = useState(1);
  const [buttonDropdownOpen, setButtonDropdownOpen] = useState(false);
  const [cardButtonDropdownOpen, setCardButtonDropdownOpen] = useState(null); // cardIdx or null
  const [showGuidelines, setShowGuidelines] = useState(false);
  const [uploadingMedia, setUploadingMedia] = useState(false);
  const [cropModalState, setCropModalState] = useState({
    isOpen: false,
    imageSrc: null,
    cardIdx: null,
    isStandardHeader: false
  });

  // Carousel Card State & Helpers
  const addCarouselCard = () => {
    const current = newTemplate.carousel_cards || [];
    if (current.length >= 10) return;
    const newIdx = current.length;
    const firstCardBtn = current[0]?.buttons?.[0];
    const defaultBtn = firstCardBtn 
      ? { type: firstCardBtn.type, text: firstCardBtn.text || "Shop Now", url: firstCardBtn.url || "https://example.com/item" }
      : { type: "URL", text: "Shop Now", url: "https://example.com/item" };

    const newCard = {
      card_index: newIdx,
      header_type: "IMAGE",
      header_url: "",
      header_handle: "",
      body_text: "Item " + (newIdx + 1) + ": Description & price",
      buttons: [defaultBtn]
    };
    setNewTemplate((prev) => ({
      ...prev,
      carousel_cards: [...current, newCard]
    }));
  };

  const removeCarouselCard = (idx) => {
    const current = newTemplate.carousel_cards || [];
    if (current.length <= 2) {
      alert("Meta requires a minimum of 2 cards in a Carousel template.");
      return;
    }
    const filtered = current.filter((_, i) => i !== idx).map((c, i) => ({ ...c, card_index: i }));
    setNewTemplate((prev) => ({
      ...prev,
      carousel_cards: filtered
    }));
  };

  const updateCarouselCard = (cardIdx, field, value) => {
    setNewTemplate((prev) => {
      const copy = [...(prev.carousel_cards || [])];
      copy[cardIdx] = { ...copy[cardIdx], [field]: value };
      return { ...prev, carousel_cards: copy };
    });
  };

  const handleCardImageUpload = async (cardIdx, e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 15 * 1024 * 1024) {
      alert("Image must be under 15 MB.");
      e.target.value = "";
      return;
    }
    // Read file as data URL to open in Crop modal
    const reader = new FileReader();
    reader.onload = () => {
      const card = (newTemplate.carousel_cards || [])[cardIdx];
      setCropModalState({
        isOpen: true,
        imageSrc: reader.result,
        cardIdx: cardIdx,
        isStandardHeader: false,
        initialPreset: card?.crop_size || "1125x600"
      });
    };
    reader.readAsDataURL(file);
    e.target.value = "";
  };

  const uploadCroppedBlob = async (cropResult, cardIdx, isStandardHeader = false) => {
    setUploadingMedia(true);
    try {
      const token = localStorage.getItem("token") || localStorage.getItem("access_token");
      let data;

      // Check if server-side crop request
      if (cropResult && cropResult.type === "server_crop") {
        const res = await api.post("/api/templates/crop-media", {
          image_url: cropResult.image_url,
          crop: cropResult.crop,
          target_width: cropResult.target_width || 1080,
          target_height: cropResult.target_height || 1080
        }, {
          headers: {
            ...(token ? { Authorization: "Bearer " + token } : {}),
            "Content-Type": "application/json"
          }
        });
        data = res.data;
      } else {
        // Blob from local file crop
        const file = new File([cropResult], `cropped_${Date.now()}.jpg`, { type: "image/jpeg" });
        const formData = new FormData();
        formData.append("file", file);
        const res = await api.post("/api/templates/upload-media", formData, {
          headers: {
            ...(token ? { Authorization: "Bearer " + token } : {}),
            "Content-Type": "multipart/form-data"
          }
        });
        data = res.data;
      }

      if (isStandardHeader) {
        setNewTemplate((prev) => ({
          ...prev,
          sample_values: {
            ...(prev.sample_values || {}),
            header_handle: data.header_handle || data.url,
            header_url: data.url,
            header_filename: data.filename
          }
        }));
      } else {
        updateCarouselCard(cardIdx, "header_url", data.url);
        updateCarouselCard(cardIdx, "header_handle", data.header_handle || data.url);
        const chosenPreset = cropResult?.preset || (cropResult?.target_width === 1125 ? "1125x600" : (cropResult?.target_width === 1200 ? "1200x900" : "1080x1080"));
        updateCarouselCard(cardIdx, "crop_size", chosenPreset);
      }
    } catch (err) {
      alert("Error uploading cropped image: " + (err.response?.data?.detail || err.message));
    } finally {
      setUploadingMedia(false);
    }
  };

  const handleMediaFileUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    // Validate size limits per Meta requirements
    const type = newTemplate.header_type;
    const maxVideoSize = 16 * 1024 * 1024; // 16 MB
    const maxImageSize = 5 * 1024 * 1024;  // 5 MB

    if (type === "VIDEO" && file.size > maxVideoSize) {
      const sizeMB = (file.size / (1024 * 1024)).toFixed(1);
      alert(`Video is too large (${sizeMB} MB).\n\nMeta limits WhatsApp template videos to a maximum of 16 MB. Please compress or trim your video to under 16 MB before uploading.`);
      e.target.value = "";
      return;
    }
    if (type === "IMAGE" && file.size > maxImageSize) {
      const sizeMB = (file.size / (1024 * 1024)).toFixed(1);
      alert(`Image is too large (${sizeMB} MB).\n\nMeta limits WhatsApp template images to a maximum of 5 MB.`);
      e.target.value = "";
      return;
    }

    setUploadingMedia(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const token = localStorage.getItem("token") || localStorage.getItem("access_token");
      const res = await api.post("/api/templates/upload-media", formData, {
        headers: {
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
          "Content-Type": "multipart/form-data"
        }
      });
      const data = res.data;
      setNewTemplate((prev) => ({
        ...prev,
        sample_values: {
          ...(prev.sample_values || {}),
          header_handle: data.header_handle || data.url,
          header_url: data.url,
          header_filename: data.filename
        }
      }));
    } catch (err) {
      alert("Error uploading media: " + (err.response?.data?.detail || err.message));
    } finally {
      setUploadingMedia(false);
      e.target.value = "";
    }
  };

  // Initialize defaults if missing
  useEffect(() => {
    setNewTemplate((prev) => ({
      ...prev,
      category: prev.category || "MARKETING",
      sub_type: prev.sub_type || "DEFAULT",
      language: prev.language || "en",
      header_type: prev.header_type || "NONE",
      header_text: prev.header_text || "",
      body_text: prev.body_text || "Hello {{1}}, welcome to JWL!",
      footer_text: prev.footer_text || "",
      buttons: prev.buttons || [],
      sample_values: prev.sample_values || { body: ["Valued Customer"] },
      validity_period_minutes: prev.validity_period_minutes || null,
      auth_config: prev.auth_config || {
        delivery_method: "ZERO_TAP",
        package_name: "",
        app_signature_hash: "",
        add_security_recommendation: true,
        add_expiry_time: false
      },
      variable_type: prev.variable_type || "Number",
      carousel_cards: prev.carousel_cards || [
        {
          card_index: 0,
          header_type: "IMAGE",
          header_url: "",
          header_handle: "",
          body_text: "Item 1: Exclusive Design & Pricing",
          buttons: [{ type: "URL", text: "Shop Now", url: "https://example.com/item1" }]
        },
        {
          card_index: 1,
          header_type: "IMAGE",
          header_url: "",
          header_handle: "",
          body_text: "Item 2: Special Festive Collection",
          buttons: [{ type: "URL", text: "Shop Now", url: "https://example.com/item2" }]
        }
      ]
    }));
  }, []);

  const category = newTemplate.category || "MARKETING";
  const subType = newTemplate.sub_type || "DEFAULT";

  // Parse {{1}}, {{2}}... variables from body
  const rawMatches = [...(newTemplate.body_text || "").matchAll(/\{\{([^}]+)\}\}/g)].map((m) => m[1].trim());
  const bodyVariables = [...new Set(rawMatches)];

  // Validation rules based on Meta Guidelines
  const nonNumericVariables = bodyVariables.filter((v) => !/^\d+$/ .test(v));
  const numericIds = bodyVariables.filter((v) => /^\d+$/ .test(v)).map((n) => parseInt(n, 10)).sort((a, b) => a - b);
  
  // Check sequence starting at 1: [1, 2, 3...]
  const isSequenceValid = numericIds.length === 0 || (
    numericIds[0] === 1 && numericIds.every((val, idx) => val === idx + 1)
  );

  const missingSamples = (newTemplate.sample_values?.body || []).length < bodyVariables.length ||
    bodyVariables.some((_, idx) => !(newTemplate.sample_values?.body?.[idx] || "").trim());

  const validationErrors = [];
  if (nonNumericVariables.length > 0) {
    validationErrors.push(`Named variables detected: ${nonNumericVariables.map(v => `{{${v}}}`).join(", ")}. Meta requires numbered variables e.g. {{1}}, {{2}}.`);
  }
  if (!isSequenceValid) {
    validationErrors.push(`Variables must start at {{1}} and be sequential without skipping numbers. Found: ${numericIds.map(n => `{{${n}}}`).join(", ")}.`);
  }
  if (missingSamples && bodyVariables.length > 0) {
    validationErrors.push(`Meta requires sample text for all ${bodyVariables.length} variable(s) before submission.`);
  }

  // Helper to wrap selected text with markdown or insert placeholder
  const applyFormattingToBody = (wrapper, placeholder = "text") => {
    const textarea = document.getElementById("template-body-textarea");
    if (!textarea) {
      setNewTemplate((prev) => ({ ...prev, body_text: (prev.body_text || "") + `${wrapper}${placeholder}${wrapper}` }));
      return;
    }
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    const current = newTemplate.body_text || "";
    let selected = current.substring(start, end);

    let replacement = "";

    if (selected.length > 0) {
      // Toggle off if already wrapped with this wrapper
      const wLen = wrapper.length;
      if (selected.startsWith(wrapper) && selected.endsWith(wrapper) && selected.length >= wLen * 2) {
        replacement = selected.substring(wLen, selected.length - wLen);
      } else {
        // WhatsApp punctuation cleanup: move trailing punctuation (: ! ? . ,) outside the bold/italic stars
        let trailingPunct = "";
        const punctMatch = selected.match(/([:!?,.]+)\s*$/);
        if (punctMatch) {
          trailingPunct = punctMatch[0];
          selected = selected.substring(0, selected.length - trailingPunct.length);
        }
        replacement = `${wrapper}${selected}${wrapper}${trailingPunct}`;
      }
    } else {
      replacement = `${wrapper}${placeholder}${wrapper}`;
    }

    const updated = current.substring(0, start) + replacement + current.substring(end);
    setNewTemplate((prev) => ({ ...prev, body_text: updated }));
    setTimeout(() => {
      textarea.focus();
      textarea.setSelectionRange(
        selected.length > 0 ? start : start + wrapper.length,
        selected.length > 0 ? start + replacement.length : start + wrapper.length + placeholder.length
      );
    }, 10);
  };

  // Helper for Carousel Card body formatting
  const applyFormattingToCardBody = (cardIdx, wrapper, placeholder = "text") => {
    const textarea = document.getElementById(`carousel-card-body-${cardIdx}`);
    const card = (newTemplate.carousel_cards || [])[cardIdx];
    const current = card?.body_text || "";

    if (!textarea) {
      updateCarouselCard(cardIdx, "body_text", current + `${wrapper}${placeholder}${wrapper}`);
      return;
    }

    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    let selected = current.substring(start, end);

    let replacement = "";
    if (selected.length > 0) {
      const wLen = wrapper.length;
      if (selected.startsWith(wrapper) && selected.endsWith(wrapper) && selected.length >= wLen * 2) {
        replacement = selected.substring(wLen, selected.length - wLen);
      } else {
        let trailingPunct = "";
        const punctMatch = selected.match(/([:!?,.]+)\s*$/);
        if (punctMatch) {
          trailingPunct = punctMatch[0];
          selected = selected.substring(0, selected.length - trailingPunct.length);
        }
        replacement = `${wrapper}${selected}${wrapper}${trailingPunct}`;
      }
    } else {
      replacement = `${wrapper}${placeholder}${wrapper}`;
    }

    const updated = current.substring(0, start) + replacement + current.substring(end);
    updateCarouselCard(cardIdx, "body_text", updated);
    setTimeout(() => {
      textarea.focus();
      textarea.setSelectionRange(
        selected.length > 0 ? start : start + wrapper.length,
        selected.length > 0 ? start + replacement.length : start + wrapper.length + placeholder.length
      );
    }, 10);
  };

  // Helper to insert markdown or variables into body textarea
  const insertIntoBody = (textToInsert) => {
    const textarea = document.getElementById("template-body-textarea");
    if (!textarea) {
      setNewTemplate((prev) => ({ ...prev, body_text: (prev.body_text || "") + textToInsert }));
      return;
    }
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    const current = newTemplate.body_text || "";
    const updated = current.substring(0, start) + textToInsert + current.substring(end);
    setNewTemplate((prev) => ({ ...prev, body_text: updated }));
    setTimeout(() => {
      textarea.focus();
      textarea.setSelectionRange(start + textToInsert.length, start + textToInsert.length);
    }, 10);
  };

  const handleAddNextVariable = () => {
    const nextIndex = bodyVariables.length + 1;
    insertIntoBody(`{{${nextIndex}}}`);
  };

  // Button management
  const addButton = (type) => {
    const currentButtons = newTemplate.buttons || [];
    if (currentButtons.length >= 10) return;

    let newBtn = { type, text: "" };
    if (type === "QUICK_REPLY") {
      newBtn.text = `Option ${currentButtons.length + 1}`;
    } else if (type === "URL") {
      newBtn.text = "Visit Website";
      newBtn.url = "https://example.com";
    } else if (type === "PHONE_NUMBER") {
      newBtn.text = "Call Us";
      newBtn.phone_number = "+919876543210";
    } else if (type === "COPY_CODE") {
      newBtn.text = "Copy Offer Code";
      newBtn.example = "OFFER20";
    } else if (type === "FLOW") {
      newBtn.text = "View Flow";
      newBtn.navigate_screen = "START";
    }
    setNewTemplate((prev) => ({
      ...prev,
      buttons: [...currentButtons, newBtn]
    }));
    setButtonDropdownOpen(false);
  };

  const removeButton = (idx) => {
    setNewTemplate((prev) => ({
      ...prev,
      buttons: (prev.buttons || []).filter((_, i) => i !== idx)
    }));
  };

  const updateButton = (idx, field, val) => {
    setNewTemplate((prev) => {
      const copy = [...(prev.buttons || [])];
      copy[idx] = { ...copy[idx], [field]: val };
      return { ...prev, buttons: copy };
    });
  };

  // Render WhatsApp markdown (*bold*, **bold**, _italic_, ~strike~, ```code```) to React elements
  const renderFormattedWhatsAppText = (rawText) => {
    if (!rawText) return null;
    const lines = rawText.split("\n");
    return lines.map((line, lineIdx) => {
      // Regex parsing double or single asterisk bold, italic, strike, code
      const parts = [];
      const regex = /(\*{1,2}[^\*]+\*{1,2}|_[^_]+_|~[^~]+~|```[^`]+```)/g;
      let lastIndex = 0;
      let match;
      while ((match = regex.exec(line)) !== null) {
        if (match.index > lastIndex) {
          parts.push(line.substring(lastIndex, match.index));
        }
        const token = match[0];
        if (token.startsWith("**") && token.endsWith("**") && token.length >= 4) {
          parts.push(<strong key={`${lineIdx}-${match.index}`} className="font-extrabold text-gray-950">{token.slice(2, -2)}</strong>);
        } else if (token.startsWith("*") && token.endsWith("*") && token.length >= 2) {
          parts.push(<strong key={`${lineIdx}-${match.index}`} className="font-bold text-gray-950">{token.slice(1, -1)}</strong>);
        } else if (token.startsWith("_") && token.endsWith("_")) {
          parts.push(<em key={`${lineIdx}-${match.index}`} className="italic">{token.slice(1, -1)}</em>);
        } else if (token.startsWith("~") && token.endsWith("~")) {
          parts.push(<del key={`${lineIdx}-${match.index}`} className="line-through opacity-75">{token.slice(1, -1)}</del>);
        } else if (token.startsWith("```") && token.endsWith("```")) {
          parts.push(<code key={`${lineIdx}-${match.index}`} className="font-mono bg-gray-100 px-1 py-0.5 rounded text-[11px] text-gray-800">{token.slice(3, -3)}</code>);
        } else {
          parts.push(token);
        }
        lastIndex = regex.lastIndex;
      }
      if (lastIndex < line.length) {
        parts.push(line.substring(lastIndex));
      }

      return (
        <React.Fragment key={lineIdx}>
          {parts.length > 0 ? parts : "\u00A0"}
          {lineIdx < lines.length - 1 && <br />}
        </React.Fragment>
      );
    });
  };

  // Replace {{1}}, {{2}} with samples in live preview
  const getRenderedPreviewBody = () => {
    let text = newTemplate.body_text || "Your template message text will appear here...";
    const samples = (newTemplate.sample_values && newTemplate.sample_values.body) || [];
    bodyVariables.forEach((v, idx) => {
      const sample = samples[idx] || (newTemplate.variable_mappings && newTemplate.variable_mappings[v]?.value) || `[${v}]`;
      text = text.replace(new RegExp(`\\{\\{${v}\\}\\}`, "g"), sample);
    });
    return text;
  };

  // Helper to resolve media URL for preview
  const getPreviewMediaUrl = () => {
    const raw = newTemplate.sample_values?.header_url || "";
    if (!raw) return "";
    if (raw.startsWith("http://") || raw.startsWith("https://") || raw.startsWith("blob:") || raw.startsWith("data:")) {
      return raw;
    }
    const base = getApiBaseUrl().replace(/\/+$/, "");
    return `${base}${raw.startsWith("/") ? "" : "/"}${raw}`;
  };

  // Sub-type presets per category
  const getSubtypesForCategory = (cat) => {
    if (cat === "MARKETING") {
      return [
        { id: "DEFAULT", title: "Default", desc: "Send messages with media and customised buttons to engage your customers." },
        { id: "CAROUSEL", title: "Carousel (Multi-Card)", desc: "Send 2 to 10 scrollable cards with product photos, descriptions, and action buttons." },
        { id: "CATALOGUE", title: "Catalogue", desc: "Send messages that drive sales by connecting your product catalogue." },
        { id: "FLOWS", title: "Flows", desc: "Send a form to capture customer interests, appointment requests or run surveys." },
        { id: "ORDER_DETAILS", title: "Order details", desc: "Send messages through which customers can pay you." },
        { id: "CALLING_PERMISSION", title: "Calling permissions request", desc: "Ask customers if you can call them on WhatsApp." }
      ];
    }
    if (cat === "UTILITY") {
      return [
        { id: "DEFAULT", title: "Default", desc: "Send messages about an existing order or account." },
        { id: "FLOWS", title: "Flows", desc: "Send a form to collect feedback, send reminders or manage orders." },
        { id: "ORDER_STATUS", title: "Order status", desc: "Send messages to tell customers about the progress of their orders." },
        { id: "ORDER_DETAILS", title: "Order details", desc: "Send messages through which customers can pay you." },
        { id: "CALLING_PERMISSION", title: "Calling permissions request", desc: "Ask customers if you can call them on WhatsApp." }
      ];
    }
    if (cat === "AUTHENTICATION") {
      return [
        { id: "OTP", title: "One-time passcode", desc: "Send codes to verify a transaction or login." }
      ];
    }
    return [];
  };

  return (
    <div className="fixed inset-0 bg-black/60 backdrop-blur-xs flex items-center justify-center p-3 sm:p-6 z-50 animate-in fade-in duration-200">
      <div className="bg-[#F8FAFC] rounded-2xl w-full max-w-6xl shadow-2xl border border-gray-200 flex flex-col max-h-[92vh] overflow-hidden">
        
        {/* Modal Top Header */}
        <div className="px-6 py-4 bg-white border-b border-gray-200 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-emerald-50 text-[#25D366] flex items-center justify-center font-black">
              <Megaphone className="w-4 h-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs text-gray-500 font-medium">WhatsApp Manager</span>
                <span className="text-xs text-gray-400">/</span>
                <h2 className="text-sm font-bold text-gray-900">{newTemplate?.id ? "Edit Template" : "Create Template"}</h2>
              </div>
              <p className="text-xs text-gray-400">{newTemplate?.id ? `Update and re-submit ${newTemplate.template_name} to Meta & CRM` : "Configure Meta Graph API compliant templates with live WhatsApp device preview"}</p>
            </div>
          </div>

          {/* Stepper Progress */}
          <div className="hidden md:flex items-center gap-4 text-xs">
            <button
              type="button"
              onClick={() => setStep(1)}
              className={`flex items-center gap-1.5 font-bold transition ${step === 1 ? "text-emerald-600" : "text-gray-400"}`}
            >
              <span className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] ${step === 1 ? "bg-emerald-600 text-white" : "bg-gray-200 text-gray-600"}`}>1</span>
              Set up template
            </button>
            <ChevronRight className="w-3.5 h-3.5 text-gray-300" />
            <button
              type="button"
              onClick={() => setStep(2)}
              className={`flex items-center gap-1.5 font-bold transition ${step === 2 ? "text-emerald-600" : "text-gray-400"}`}
            >
              <span className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] ${step === 2 ? "bg-emerald-600 text-white" : "bg-gray-200 text-gray-600"}`}>2</span>
              Edit template
            </button>
            <ChevronRight className="w-3.5 h-3.5 text-gray-300" />
            <button
              type="button"
              onClick={() => setStep(3)}
              className={`flex items-center gap-1.5 font-bold transition ${step === 3 ? "text-emerald-600" : "text-gray-400"}`}
            >
              <span className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] ${step === 3 ? "bg-emerald-600 text-white" : "bg-gray-200 text-gray-600"}`}>3</span>
              Submit for Review
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setShowGuidelines(!showGuidelines)}
              className="flex items-center gap-1.5 text-xs text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 px-3 py-1.5 rounded-lg font-bold transition"
            >
              <HelpCircle className="w-3.5 h-3.5 text-blue-600" />
              Meta Rules & Tips
            </button>
            <button onClick={onClose} className="p-1 rounded-lg text-gray-400 hover:text-gray-700 hover:bg-gray-100 transition">
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Collapsible Meta Guidelines Drawer */}
        {showGuidelines && (
          <div className="bg-amber-50 border-b border-amber-200 px-6 py-3 text-xs text-amber-900 grid grid-cols-1 md:grid-cols-3 gap-4 animate-in slide-in-from-top-2">
            <div>
              <p className="font-bold uppercase tracking-wider text-amber-800 text-[10px] mb-1">
                Variable Placeholders
              </p>
              <ul className="list-disc list-inside space-y-0.5 text-[11px] text-amber-950">
                <li>Must use sequential numbers: <code className="bg-white/80 px-1 rounded">{"{{1}}"}</code>, <code className="bg-white/80 px-1 rounded">{"{{2}}"}</code>.</li>
                <li>Do NOT use named tags like <code className="bg-red-100 px-1 rounded">{"{{name}}"}</code>.</li>
                <li>Never start or end a message with a variable alone.</li>
              </ul>
            </div>
            <div>
              <p className="font-bold uppercase tracking-wider text-amber-800 text-[10px] mb-1">
                Review Sample Values
              </p>
              <ul className="list-disc list-inside space-y-0.5 text-[11px] text-amber-950">
                <li>Meta requires real sample text for every variable.</li>
                <li>Never submit empty sample inputs in Step 3.</li>
                <li>Do not use sensitive customer information.</li>
              </ul>
            </div>
            <div>
              <p className="font-bold uppercase tracking-wider text-amber-800 text-[10px] mb-1">
                Categories & Buttons
              </p>
              <ul className="list-disc list-inside space-y-0.5 text-[11px] text-amber-950">
                <li>Promotional texts must use <code className="bg-white/80 px-1 rounded">MARKETING</code>.</li>
                <li>Order notifications must use <code className="bg-white/80 px-1 rounded">UTILITY</code>.</li>
                <li>Max 10 buttons. Button label max 25 chars.</li>
              </ul>
            </div>
          </div>
        )}

        {/* Modal Main Content Area (Form on Left, Live Phone on Right) */}
        <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 overflow-hidden bg-white">
          
          {/* LEFT COLUMN: Controls & Wizard Steps (Col 7) */}
          <div className="lg:col-span-7 p-6 overflow-y-auto space-y-6 border-r border-gray-100 max-h-[calc(92vh-120px)]">
            
            {/* ═══════════════════════ STEP 1: SET UP TEMPLATE ═══════════════════════ */}
            {step === 1 && (
              <div className="space-y-6 animate-in fade-in">
                <div>
                  <h3 className="text-base font-bold text-gray-900">Set up your template</h3>
                  <p className="text-xs text-gray-500 mt-0.5">
                    Choose the category that best describes your message template. Then, select the type of message that you want to send.
                  </p>
                </div>

                {/* Category Tabs: Marketing | Utility | Authentication */}
                <div className="grid grid-cols-3 gap-2 p-1.5 bg-gray-100 rounded-xl">
                  {[
                    { id: "MARKETING", label: "Marketing", icon: Megaphone },
                    { id: "UTILITY", label: "Utility", icon: Bell },
                    { id: "AUTHENTICATION", label: "Authentication", icon: KeyRound }
                  ].map((tab) => {
                    const Icon = tab.icon;
                    const isSelected = category === tab.id;
                    return (
                      <button
                        key={tab.id}
                        type="button"
                        onClick={() => {
                          const newCat = tab.id;
                          const defaultSub = getSubtypesForCategory(newCat)[0]?.id || "DEFAULT";
                          setNewTemplate((prev) => ({
                            ...prev,
                            category: newCat,
                            sub_type: defaultSub,
                            header_type: newCat === "AUTHENTICATION" ? "NONE" : prev.header_type
                          }));
                        }}
                        className={`flex items-center justify-center gap-2 py-2.5 px-3 rounded-lg text-xs font-bold transition shadow-xs ${
                          isSelected
                            ? "bg-white text-gray-900 shadow-sm border border-gray-200"
                            : "text-gray-600 hover:text-gray-900"
                        }`}
                      >
                        <Icon className={`w-3.5 h-3.5 ${isSelected ? "text-emerald-600" : "text-gray-500"}`} />
                        {tab.label}
                      </button>
                    );
                  })}
                </div>

                {/* Sub-types radio cards */}
                <div className="space-y-2.5">
                  <label className="block text-xs font-bold uppercase text-gray-600">Select Template Sub-type</label>
                  {getSubtypesForCategory(category).map((st) => {
                    const isChecked = subType === st.id;
                    return (
                      <label
                        key={st.id}
                        onClick={() => setNewTemplate((prev) => ({ ...prev, sub_type: st.id }))}
                        className={`flex items-start gap-3 p-3.5 rounded-xl border cursor-pointer transition ${
                          isChecked
                            ? "border-emerald-500 bg-emerald-50/50 shadow-xs"
                            : "border-gray-200 hover:border-gray-300 bg-white"
                        }`}
                      >
                        <input
                          type="radio"
                          name="sub_type_radio"
                          checked={isChecked}
                          onChange={() => {}}
                          className="mt-0.5 text-emerald-600 focus:ring-emerald-500"
                        />
                        <div className="flex-1">
                          <p className="text-xs font-bold text-gray-900">{st.title}</p>
                          <p className="text-[11px] text-gray-500 mt-0.5">{st.desc}</p>
                        </div>
                      </label>
                    );
                  })}
                </div>

                {/* Helper notice */}
                <div className="p-3.5 bg-blue-50 border border-blue-100 rounded-xl flex items-start gap-2.5">
                  <Info className="w-4 h-4 text-blue-600 mt-0.5 shrink-0" />
                  <p className="text-[11px] text-blue-700 leading-relaxed">
                    Templates will be registered directly in Meta's Business Catalog and synchronized with JWL WhatsApp CRM. Meta review typically takes under 1 minute.
                  </p>
                </div>
              </div>
            )}

            {/* ═══════════════════════ STEP 2: EDIT TEMPLATE ═══════════════════════ */}
            {step === 2 && (
              <div className="space-y-6 animate-in fade-in">
                {/* Header Summary Pill */}
                <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <div className="w-6 h-6 rounded-md bg-emerald-600 text-white flex items-center justify-center text-xs font-bold">
                      {category[0]}
                    </div>
                    <div>
                      <span className="text-xs font-bold text-gray-900">{newTemplate.template_name || "untitled_template"}</span>
                      <span className="text-[10px] text-gray-500 ml-2 font-mono">[{category} • {subType}]</span>
                    </div>
                  </div>
                  <span className="text-[10px] uppercase font-bold text-emerald-700 bg-emerald-100 px-2 py-0.5 rounded">
                    {newTemplate.language}
                  </span>
                </div>

                {/* Name & Language */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                  <div>
                    <div className="flex items-center justify-between mb-1">
                      <label className="text-xs font-bold uppercase text-gray-700">Template Identifier</label>
                      <span className="text-[10px] text-gray-400 font-mono">{(newTemplate.template_name || "").length}/512</span>
                    </div>
                    <input
                      type="text"
                      placeholder="e.g. spring_collection_launch"
                      value={newTemplate.template_name || ""}
                      onChange={(e) =>
                        setNewTemplate({
                          ...newTemplate,
                          template_name: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_")
                        })
                      }
                      className="w-full px-3 py-2 border border-gray-300 rounded-lg text-xs font-mono focus:outline-none focus:ring-2 focus:ring-[#25D366]"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-bold uppercase text-gray-700 mb-1">Select Language</label>
                    <select
                      value={newTemplate.language || "en"}
                      onChange={(e) => setNewTemplate({ ...newTemplate, language: e.target.value })}
                      className="w-full px-3 py-2 border border-gray-300 rounded-lg text-xs focus:outline-none focus:ring-2 focus:ring-[#25D366]"
                    >
                      <optgroup label="English">
                        <option value="en">English (en)</option>
                        <option value="en_IN">English (IND) (en_IN)</option>
                        <option value="en_US">English (US) (en_US)</option>
                        <option value="en_GB">English (UK) (en_GB)</option>
                      </optgroup>
                      <optgroup label="Indian Regional">
                        <option value="gu">ગુજરાતી (gu)</option>
                        <option value="hi">हिंदी (hi)</option>
                        <option value="mr">मराठी (mr)</option>
                        <option value="ta">தமிழ் (ta)</option>
                        <option value="te">తెలుగు (te)</option>
                        <option value="bn">বাংলা (bn)</option>
                        <option value="kn">ಕನ್ನಡ (kn)</option>
                        <option value="ml">മലയാളം (ml)</option>
                        <option value="pa">ਪੰਜਾਬੀ (pa)</option>
                      </optgroup>
                      <optgroup label="International">
                        <option value="ar">العربية (ar)</option>
                        <option value="es">Español (es)</option>
                        <option value="pt_BR">Português (BR) (pt_BR)</option>
                        <option value="fr">Français (fr)</option>
                        <option value="de">Deutsch (de)</option>
                        <option value="id">Bahasa Indonesia (id)</option>
                      </optgroup>
                    </select>
                  </div>
                </div>

                {/* Variable Type selector */}
                {category !== "AUTHENTICATION" && (
                  <div className="p-3 bg-gray-50 border border-gray-200 rounded-xl flex items-center justify-between">
                    <div>
                      <p className="text-xs font-bold text-gray-800">Type of variable</p>
                      <p className="text-[11px] text-gray-500">Number ({`{{1}}`}, {`{{2}}`}) or descriptive text format</p>
                    </div>
                    <select
                      value={newTemplate.variable_type || "Number"}
                      onChange={(e) => setNewTemplate({ ...newTemplate, variable_type: e.target.value })}
                      className="px-3 py-1.5 bg-white border border-gray-300 rounded-lg text-xs font-medium"
                    >
                      <option value="Number">Number (e.g. {"{{1}}"})</option>
                      <option value="Name">Name (e.g. {"{{name}}"})</option>
                    </select>
                  </div>
                )}

                {/* ── HEADER SECTION ── */}
                {category !== "AUTHENTICATION" && subType !== "ORDER_STATUS" && subType !== "CAROUSEL" && (
                  <div className="space-y-3 pt-2 border-t border-gray-200">
                    <div className="flex items-center justify-between">
                      <label className="text-xs font-bold uppercase text-gray-700">Header • Optional</label>
                      <div className="flex items-center gap-1">
                        {[
                          { id: "NONE", label: "None", icon: FileText },
                          { id: "TEXT", label: "Text", icon: FileText },
                          { id: "IMAGE", label: "Image", icon: ImageIcon },
                          { id: "VIDEO", label: "Video", icon: Video },
                          { id: "DOCUMENT", label: "Document", icon: FileSpreadsheet },
                          { id: "LOCATION", label: "Location", icon: MapPin }
                        ].map((fmt) => {
                          const Icon = fmt.icon;
                          const isSel = (newTemplate.header_type || "NONE") === fmt.id;
                          return (
                            <button
                              key={fmt.id}
                              type="button"
                              onClick={() => setNewTemplate({ ...newTemplate, header_type: fmt.id })}
                              className={`px-2 py-1 rounded text-[11px] font-bold flex items-center gap-1 transition ${
                                isSel ? "bg-emerald-600 text-white" : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                              }`}
                            >
                              <Icon className="w-3 h-3" />
                              {fmt.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {newTemplate.header_type === "TEXT" && (
                      <div>
                        <div className="flex items-center justify-between mb-1">
                          <span className="text-[11px] text-gray-500">Header line</span>
                          <span className="text-[10px] text-gray-400 font-mono">{(newTemplate.header_text || "").length}/60</span>
                        </div>
                        <input
                          type="text"
                          maxLength={60}
                          placeholder="e.g. Special Festive Offer from JWL"
                          value={newTemplate.header_text || ""}
                          onChange={(e) => setNewTemplate({ ...newTemplate, header_text: e.target.value })}
                          className="w-full px-3 py-2 border border-gray-300 rounded-lg text-xs focus:ring-2 focus:ring-[#25D366]"
                        />
                      </div>
                    )}

                    {["IMAGE", "VIDEO", "DOCUMENT"].includes(newTemplate.header_type) && (
                      <div className="p-4 border-2 border-dashed border-gray-300 rounded-xl bg-gray-50 space-y-3">
                        <div className="text-center">
                          <ImageIcon className="w-6 h-6 text-emerald-600 mx-auto mb-1" />
                          <p className="text-xs font-bold text-gray-800">
                            Upload or Map Sample {newTemplate.header_type}
                          </p>
                          <p className="text-[11px] text-gray-500">
                            {newTemplate.header_type === "VIDEO" && "Max size 16 MB (.mp4 recommended). Required by Meta for template review approval."}
                            {newTemplate.header_type === "IMAGE" && "Max size 5 MB (.jpg, .png). Required by Meta for template review approval."}
                            {newTemplate.header_type === "DOCUMENT" && "Max size 100 MB (.pdf). Required by Meta for template review approval."}
                          </p>
                        </div>

                        {/* File Upload Button */}
                        <div className="flex items-center justify-center gap-3">
                          <label className={`cursor-pointer flex items-center gap-2 px-3.5 py-1.5 rounded-lg text-xs font-semibold shadow-xs ${
                            uploadingMedia 
                              ? "bg-gray-200 text-gray-500 cursor-not-allowed" 
                              : "bg-white border border-gray-300 hover:bg-gray-100 text-gray-700"
                          }`}>
                            <Upload className="w-3.5 h-3.5 text-emerald-600" />
                            {uploadingMedia ? "Uploading..." : `Upload ${newTemplate.header_type} File`}
                            <input
                              type="file"
                              className="hidden"
                              accept={
                                newTemplate.header_type === "IMAGE" ? "image/*" :
                                newTemplate.header_type === "VIDEO" ? "video/*" : ".pdf,.doc,.docx"
                              }
                              disabled={uploadingMedia}
                              onChange={handleMediaFileUpload}
                            />
                          </label>
                          <span className="text-xs text-gray-400 font-semibold">OR</span>
                        </div>

                        {/* URL Direct Input */}
                        <div>
                          <div className="flex items-center gap-1.5 mb-1 text-[11px] font-semibold text-gray-600">
                            <LinkIcon className="w-3 h-3 text-blue-600" />
                            Direct {newTemplate.header_type} URL (Shopify / Public CDN):
                          </div>
                          <input
                            type="url"
                            placeholder={
                              newTemplate.header_type === "IMAGE" ? "https://cdn.shopify.com/.../jewelry.jpg" :
                              newTemplate.header_type === "VIDEO" ? "https://cdn.shopify.com/.../promo.mp4" : "https://example.com/catalog.pdf"
                            }
                            value={newTemplate.sample_values?.header_url || ""}
                            onChange={(e) => {
                              const val = e.target.value;
                              setNewTemplate((prev) => ({
                                ...prev,
                                sample_values: {
                                  ...(prev.sample_values || {}),
                                  header_url: val,
                                  header_handle: val
                                }
                              }));
                            }}
                            className="w-full px-3 py-1.5 border border-gray-300 rounded-lg text-xs bg-white focus:ring-2 focus:ring-[#25D366]"
                          />
                        </div>

                        {/* Display Attached State */}
                        {(newTemplate.sample_values?.header_url || newTemplate.sample_values?.header_filename) && (
                          <div className="p-2 bg-emerald-50 border border-emerald-200 rounded-lg flex items-center justify-between text-xs text-emerald-900">
                            <div className="flex items-center gap-2 truncate">
                              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                              <span className="font-semibold truncate">
                                Attached: {newTemplate.sample_values?.header_filename || newTemplate.sample_values?.header_url}
                              </span>
                            </div>
                            <button
                              type="button"
                              onClick={() => {
                                setNewTemplate((prev) => ({
                                  ...prev,
                                  sample_values: {
                                    ...(prev.sample_values || {}),
                                    header_url: "",
                                    header_handle: "",
                                    header_filename: ""
                                  }
                                }));
                              }}
                              className="text-red-500 hover:text-red-700 font-bold ml-2 text-[11px]"
                            >
                              Clear
                            </button>
                          </div>
                        )}
                      </div>
                    )}

                    {newTemplate.header_type === "LOCATION" && (
                      <div className="p-4 bg-gray-50 border border-gray-200 rounded-xl space-y-3">
                        <div className="flex items-center gap-2 text-xs font-bold text-gray-800">
                          <MapPin className="w-4 h-4 text-rose-500" />
                          Showroom / Store Location Coordinates
                        </div>
                        <div className="grid grid-cols-2 gap-2">
                          <div>
                            <span className="text-[11px] text-gray-500">Latitude</span>
                            <input
                              type="text"
                              placeholder="e.g. 21.1702"
                              value={newTemplate.sample_values?.latitude || ""}
                              onChange={(e) => {
                                const lat = e.target.value;
                                setNewTemplate((prev) => ({
                                  ...prev,
                                  sample_values: { ...(prev.sample_values || {}), latitude: lat }
                                }));
                              }}
                              className="w-full px-3 py-1.5 border border-gray-300 rounded-lg text-xs bg-white"
                            />
                          </div>
                          <div>
                            <span className="text-[11px] text-gray-500">Longitude</span>
                            <input
                              type="text"
                              placeholder="e.g. 72.8311"
                              value={newTemplate.sample_values?.longitude || ""}
                              onChange={(e) => {
                                const lng = e.target.value;
                                setNewTemplate((prev) => ({
                                  ...prev,
                                  sample_values: { ...(prev.sample_values || {}), longitude: lng }
                                }));
                              }}
                              className="w-full px-3 py-1.5 border border-gray-300 rounded-lg text-xs bg-white"
                            />
                          </div>
                        </div>
                        <div>
                          <span className="text-[11px] text-gray-500">Location Name / Store Address</span>
                          <input
                            type="text"
                            placeholder="e.g. JWL Billion Flagship Showroom, Surat"
                            value={newTemplate.sample_values?.location_name || ""}
                            onChange={(e) => {
                              const loc = e.target.value;
                              setNewTemplate((prev) => ({
                                ...prev,
                                sample_values: { ...(prev.sample_values || {}), location_name: loc }
                              }));
                            }}
                            className="w-full px-3 py-1.5 border border-gray-300 rounded-lg text-xs bg-white"
                          />
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* ── CAROUSEL CARDS BUILDER (Only if CAROUSEL sub_type) ── */}
                {subType === "CAROUSEL" && (
                  <div className="space-y-4 pt-3 border-t border-gray-200">
                    <div>
                      <div className="flex items-center gap-2">
                        <Layers className="w-4 h-4 text-emerald-600" />
                        <label className="text-xs font-bold uppercase text-gray-800">
                          Carousel Cards ({(newTemplate.carousel_cards || []).length}/10)
                        </label>
                      </div>
                      <p className="text-[11px] text-gray-500 mt-0.5">
                        Meta requires 2 to 10 cards. Each card contains an image header, body text, and up to 2 uniform action buttons.
                      </p>
                    </div>

                    <div className="space-y-4">
                      {(newTemplate.carousel_cards || []).map((card, cIdx) => (
                        <div
                          key={cIdx}
                          className="p-4 rounded-xl border border-gray-200 bg-gray-50/70 space-y-3 relative hover:border-gray-300 transition"
                        >
                          <div className="flex items-center justify-between border-b border-gray-200 pb-2">
                            <div className="flex items-center gap-2">
                              <span className="w-6 h-6 rounded-full bg-emerald-600 text-white flex items-center justify-center text-xs font-bold">
                                {cIdx + 1}
                              </span>
                              <span className="text-xs font-bold text-gray-900">Card #{cIdx + 1}</span>
                            </div>

                            <button
                              type="button"
                              onClick={() => removeCarouselCard(cIdx)}
                              disabled={(newTemplate.carousel_cards || []).length <= 2}
                              title={(newTemplate.carousel_cards || []).length <= 2 ? "Minimum 2 cards required" : "Remove card"}
                              className="p-1 text-gray-400 hover:text-red-600 disabled:opacity-30 disabled:hover:text-gray-400 transition"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </div>

                          {/* Card Media Header */}
                          <div className="space-y-2">
                            <div className="flex items-center justify-between">
                              <label className="text-[11px] font-bold text-gray-700 uppercase">Card Media (Image)</label>
                              {card.header_url && (
                                <span className="text-[10px] text-emerald-600 font-bold flex items-center gap-1">
                                  ✓ Uploaded
                                </span>
                              )}
                            </div>

                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                              <div className="relative">
                                <input
                                  type="file"
                                  accept="image/jpeg,image/png,image/webp"
                                  onChange={(e) => handleCardImageUpload(cIdx, e)}
                                  className="hidden"
                                  id={"card-img-upload-" + cIdx}
                                />
                                <label
                                  htmlFor={"card-img-upload-" + cIdx}
                                  className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-white border border-gray-300 rounded-lg text-xs font-medium text-gray-700 hover:bg-gray-100 cursor-pointer transition shadow-2xs"
                                >
                                  <Upload className="w-3.5 h-3.5 text-gray-500" />
                                  {uploadingMedia ? "Uploading..." : "Upload Image File"}
                                </label>
                              </div>

                              <input
                                type="text"
                                placeholder="Or paste public image URL (https://...)"
                                value={card.header_url || ""}
                                onChange={(e) => updateCarouselCard(cIdx, "header_url", e.target.value)}
                                className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-xs font-mono focus:ring-2 focus:ring-[#25D366]"
                              />
                            </div>

                            {(card.header_url || card.header_handle) && (
                              <div className="flex items-center gap-3">
                                <div className="w-20 h-20 rounded-lg overflow-hidden border border-gray-200 bg-white shrink-0">
                                  <img
                                    src={
                                      (card.header_url && card.header_url.startsWith("/uploads/"))
                                        ? (import.meta.env.VITE_API_URL || "") + card.header_url
                                        : (card.header_url || card.header_handle)
                                    }
                                    alt={"Card " + (cIdx + 1)}
                                    className="w-full h-full object-cover"
                                  />
                                </div>
                                <div className="space-y-1">
                                  <div className="flex items-center gap-1.5">
                                    <p className="text-[11px] text-gray-500">Image thumbnail</p>
                                    <span className={`text-[10px] px-1.5 py-0.5 rounded-md font-semibold border ${
                                      card.crop_size === "1080x1080"
                                        ? "bg-purple-50 text-purple-700 border-purple-200"
                                        : "bg-emerald-50 text-emerald-700 border-emerald-200"
                                    }`}>
                                      {card.crop_size === "1080x1080" ? "Square 1:1" : "Meta 1.91:1 (1125×600)"}
                                    </span>
                                  </div>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const fullUrl = (card.header_url && card.header_url.startsWith("/uploads/"))
                                        ? (import.meta.env.VITE_API_URL || "") + card.header_url
                                        : (card.header_url || card.header_handle);
                                      setCropModalState({
                                        isOpen: true,
                                        imageSrc: fullUrl,
                                        cardIdx: cIdx,
                                        isStandardHeader: false,
                                        initialPreset: card.crop_size || "1125x600"
                                      });
                                    }}
                                    className="flex items-center gap-1.5 px-2.5 py-1 bg-gray-100 hover:bg-gray-200 text-gray-700 text-xs font-semibold rounded-md border border-gray-300 transition"
                                  >
                                    <CropIcon className="w-3.5 h-3.5 text-emerald-600" />
                                    Recrop / Reposition
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>

                          {/* Card Body Text */}
                          <div className="space-y-1.5">
                            <div className="flex items-center justify-between">
                              <label className="text-[11px] font-bold text-gray-700 uppercase">Card Body Text</label>
                              <span className="text-[10px] text-gray-400 font-mono">{(card.body_text || "").length}/160</span>
                            </div>

                            {/* Card Formatting Toolbar */}
                            <div className="flex items-center gap-1 p-1 bg-gray-50 border border-gray-200 rounded-lg text-gray-600">
                              <button
                                type="button"
                                onMouseDown={(e) => e.preventDefault()}
                                onClick={() => applyFormattingToCardBody(cIdx, "*", "bold")}
                                title="Bold (*selected text*)"
                                className="px-1.5 py-0.5 rounded hover:bg-gray-200 text-xs font-bold flex items-center gap-0.5"
                              >
                                <Bold className="w-3 h-3" />
                              </button>
                              <button
                                type="button"
                                onMouseDown={(e) => e.preventDefault()}
                                onClick={() => applyFormattingToCardBody(cIdx, "_", "italic")}
                                title="Italic (_selected text_)"
                                className="px-1.5 py-0.5 rounded hover:bg-gray-200 text-xs flex items-center gap-0.5"
                              >
                                <Italic className="w-3 h-3" />
                              </button>
                              <button
                                type="button"
                                onMouseDown={(e) => e.preventDefault()}
                                onClick={() => applyFormattingToCardBody(cIdx, "~", "strike")}
                                title="Strikethrough (~selected text~)"
                                className="px-1.5 py-0.5 rounded hover:bg-gray-200 text-xs flex items-center gap-0.5"
                              >
                                <Strikethrough className="w-3 h-3" />
                              </button>
                              <button
                                type="button"
                                onMouseDown={(e) => e.preventDefault()}
                                onClick={() => applyFormattingToCardBody(cIdx, "```", "code")}
                                title="Monospace (```selected text```)"
                                className="px-1.5 py-0.5 rounded hover:bg-gray-200 text-xs flex items-center gap-0.5"
                              >
                                <Code className="w-3 h-3" />
                              </button>
                            </div>

                            <textarea
                              id={`carousel-card-body-${cIdx}`}
                              rows={2}
                              maxLength={160}
                              placeholder="e.g. Gold Plated Tennis Bracelet - ₹899 (Special 20% OFF)"
                              value={card.body_text || ""}
                              onChange={(e) => {
                                // Meta strictly forbids line breaks inside carousel card body text
                                const cleaned = e.target.value.replace(/[\r\n]+/g, " ");
                                updateCarouselCard(cIdx, "body_text", cleaned);
                              }}
                              onKeyDown={(e) => {
                                if (e.key === "Enter") {
                                  e.preventDefault();
                                }
                              }}
                              className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-xs focus:ring-2 focus:ring-[#25D366]"
                            />
                            <p className="text-[10px] text-gray-400">
                              Single-line description. Meta does not permit line breaks (Enter) inside carousel cards.
                            </p>
                          </div>

                          {/* Card URL Action Button (Unique link for this card) */}
                          <div className="space-y-2 pt-1 border-t border-gray-200">
                            <label className="text-[11px] font-bold text-gray-700 uppercase">
                              Card Action Button • Website URL
                            </label>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                              <input
                                type="text"
                                placeholder="Button Label (e.g. Shop Now)"
                                value={(card.buttons && card.buttons[0] && card.buttons[0].text) || "Shop Now"}
                                onChange={(e) => {
                                  const copy = [...(card.buttons || [])];
                                  if (!copy[0]) copy[0] = { type: "URL", text: "Shop Now", url: "https://jwlbillion.com/" };
                                  copy[0] = { ...copy[0], type: "URL", text: e.target.value };
                                  updateCarouselCard(cIdx, "buttons", copy);
                                }}
                                className="px-2.5 py-1.5 bg-white border border-gray-300 rounded text-xs font-medium"
                              />
                              <input
                                type="text"
                                placeholder="Product URL (https://...)"
                                value={(card.buttons && card.buttons[0] && card.buttons[0].url) || ""}
                                onChange={(e) => {
                                  const copy = [...(card.buttons || [])];
                                  if (!copy[0]) copy[0] = { type: "URL", text: "Shop Now", url: "https://jwlbillion.com/" };
                                  copy[0] = { ...copy[0], type: "URL", url: e.target.value };
                                  updateCarouselCard(cIdx, "buttons", copy);
                                }}
                                className="px-2.5 py-1.5 bg-white border border-gray-300 rounded text-xs font-mono"
                              />
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>

                    {/* Add Card button positioned below the cards */}
                    <div className="pt-1">
                      <button
                        type="button"
                        onClick={addCarouselCard}
                        disabled={(newTemplate.carousel_cards || []).length >= 10}
                        className="w-full py-2.5 bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-300 rounded-xl text-xs font-bold transition disabled:opacity-50 text-center shadow-2xs"
                      >
                        Add Card
                      </button>
                    </div>
                  </div>
                )}

                {/* ── BODY SECTION ── */}
                <div className="space-y-2 pt-2 border-t border-gray-200">
                  <div className="flex items-center justify-between">
                    <label className="text-xs font-bold uppercase text-gray-700">
                      Message Body <span className="text-red-500">*</span>
                    </label>
                    <span className="text-[10px] text-gray-400 font-mono">{(newTemplate.body_text || "").length}/1024</span>
                  </div>

                  {/* Formatting Toolbar */}
                  <div className="flex items-center justify-between p-1.5 bg-gray-50 border border-gray-200 rounded-lg">
                    <div className="flex items-center gap-1 text-gray-600">
                      <button
                        type="button"
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => applyFormattingToBody("*", "bold")}
                        title="Bold (*selected text*)"
                        className="p-1 rounded hover:bg-gray-200 text-xs font-bold"
                      >
                        <Bold className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => applyFormattingToBody("_", "italic")}
                        title="Italic (_selected text_)"
                        className="p-1 rounded hover:bg-gray-200 text-xs"
                      >
                        <Italic className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => applyFormattingToBody("~", "strike")}
                        title="Strikethrough (~selected text~)"
                        className="p-1 rounded hover:bg-gray-200 text-xs"
                      >
                        <Strikethrough className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => applyFormattingToBody("```", "code")}
                        title="Monospace (```selected text```)"
                        className="p-1 rounded hover:bg-gray-200 text-xs"
                      >
                        <Code className="w-3.5 h-3.5" />
                      </button>
                    </div>

                    <button
                      type="button"
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={handleAddNextVariable}
                      className="flex items-center gap-1 bg-white hover:bg-gray-100 text-emerald-700 border border-emerald-300 px-2.5 py-1 rounded-md text-[11px] font-bold shadow-2xs"
                    >
                      <Plus className="w-3 h-3 text-emerald-600" />
                      Add variable ({`{{${bodyVariables.length + 1}}}`})
                    </button>
                  </div>

                  <textarea
                    id="template-body-textarea"
                    rows={5}
                    required
                    maxLength={1024}
                    placeholder="Hello {{1}}, explore our exclusive jewelry catalog with code {{2}}!"
                    value={newTemplate.body_text || ""}
                    onChange={(e) => setNewTemplate({ ...newTemplate, body_text: e.target.value })}
                    className="w-full px-3.5 py-2.5 border border-gray-300 rounded-lg text-xs focus:ring-2 focus:ring-[#25D366] font-sans leading-relaxed"
                  />
                </div>

                {/* ── FOOTER SECTION ── */}
                {category !== "AUTHENTICATION" && subType !== "CAROUSEL" && (
                  <div className="space-y-1.5 pt-2 border-t border-gray-200">
                    <div className="flex items-center justify-between">
                      <label className="text-xs font-bold uppercase text-gray-700">Footer Text • Optional</label>
                      <span className="text-[10px] text-gray-400 font-mono">{(newTemplate.footer_text || "").length}/60</span>
                    </div>
                    <input
                      type="text"
                      maxLength={60}
                      placeholder="e.g. Reply STOP to opt out • JWL Jewels"
                      value={newTemplate.footer_text || ""}
                      onChange={(e) => setNewTemplate({ ...newTemplate, footer_text: e.target.value })}
                      className="w-full px-3 py-2 border border-gray-300 rounded-lg text-xs focus:ring-2 focus:ring-[#25D366]"
                    />
                  </div>
                )}

                {/* ── INTERACTIVE BUTTONS SECTION ── */}
                <div className="space-y-3 pt-2 border-t border-gray-200">
                  <div className="flex items-center justify-between">
                    <div>
                      <label className="text-xs font-bold uppercase text-gray-700">Buttons • Optional</label>
                      <p className="text-[10px] text-gray-400">
                        {subType === "CAROUSEL"
                          ? "Add common action button(s) applied to all carousel cards (e.g. Request a Callback)"
                          : "Add up to 10 buttons (Quick Replies, URL, Calls, Flows)"}
                      </p>
                    </div>

                    {/* Add button dropdown */}
                    <div className="relative">
                      <button
                        type="button"
                        onClick={() => setButtonDropdownOpen(!buttonDropdownOpen)}
                        disabled={(newTemplate.buttons || []).length >= (subType === "CAROUSEL" ? 1 : 10)}
                        className="flex items-center gap-1.5 bg-gray-100 hover:bg-gray-200 border border-gray-300 text-gray-800 px-3 py-1.5 rounded-lg text-xs font-bold shadow-2xs transition disabled:opacity-50"
                      >
                        <Plus className="w-3.5 h-3.5" />
                        Add Button
                      </button>

                      {buttonDropdownOpen && (
                        <div className="absolute right-0 mt-1 w-52 bg-white rounded-xl shadow-xl border border-gray-200 py-1.5 z-20 animate-in fade-in">
                          <button
                            type="button"
                            onClick={() => addButton("QUICK_REPLY")}
                            className="w-full text-left px-3 py-2 text-xs font-medium text-gray-700 hover:bg-gray-100 flex items-center gap-2"
                          >
                            <Layers className="w-3.5 h-3.5 text-gray-500" />
                            Custom (Quick Reply)
                          </button>
                          <button
                            type="button"
                            onClick={() => addButton("URL")}
                            className="w-full text-left px-3 py-2 text-xs font-medium text-gray-700 hover:bg-gray-100 flex items-center gap-2"
                          >
                            <ExternalLink className="w-3.5 h-3.5 text-blue-500" />
                            Visit website
                          </button>
                          <button
                            type="button"
                            onClick={() => addButton("PHONE_NUMBER")}
                            className="w-full text-left px-3 py-2 text-xs font-medium text-gray-700 hover:bg-gray-100 flex items-center gap-2"
                          >
                            <Phone className="w-3.5 h-3.5 text-emerald-500" />
                            Call phone number
                          </button>
                          <button
                            type="button"
                            onClick={() => addButton("COPY_CODE")}
                            className="w-full text-left px-3 py-2 text-xs font-medium text-gray-700 hover:bg-gray-100 flex items-center gap-2"
                          >
                            <Copy className="w-3.5 h-3.5 text-amber-500" />
                            Copy offer code
                          </button>
                          {subType !== "CAROUSEL" && (
                            <button
                              type="button"
                              onClick={() => addButton("FLOW")}
                              className="w-full text-left px-3 py-2 text-xs font-medium text-gray-700 hover:bg-gray-100 flex items-center gap-2"
                            >
                              <FileText className="w-3.5 h-3.5 text-purple-500" />
                              Complete flow
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Button list */}
                  {(newTemplate.buttons || []).map((btn, idx) => (
                    <div key={idx} className="p-3 bg-gray-50 border border-gray-200 rounded-xl space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-gray-500 bg-white px-2 py-0.5 rounded border border-gray-200">
                          Button #{idx + 1} • {btn.type}
                        </span>
                        <button
                          type="button"
                          onClick={() => removeButton(idx)}
                          className="text-red-500 hover:text-red-700 text-xs p-1"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>

                      <div className="grid grid-cols-2 gap-2">
                        <input
                          type="text"
                          maxLength={25}
                          placeholder="Button label (e.g. Shop Now)"
                          value={btn.text || ""}
                          onChange={(e) => updateButton(idx, "text", e.target.value)}
                          className="px-2.5 py-1.5 border border-gray-300 rounded-lg text-xs bg-white"
                        />
                        {btn.type === "URL" && (
                          <input
                            type="url"
                            placeholder="https://example.com/item"
                            value={btn.url || ""}
                            onChange={(e) => updateButton(idx, "url", e.target.value)}
                            className="px-2.5 py-1.5 border border-gray-300 rounded-lg text-xs bg-white"
                          />
                        )}
                        {btn.type === "PHONE_NUMBER" && (
                          <input
                            type="tel"
                            placeholder="+919876543210"
                            value={btn.phone_number || ""}
                            onChange={(e) => updateButton(idx, "phone_number", e.target.value)}
                            className="px-2.5 py-1.5 border border-gray-300 rounded-lg text-xs bg-white"
                          />
                        )}
                        {btn.type === "COPY_CODE" && (
                          <input
                            type="text"
                            placeholder="Discount code (e.g. SAVE20)"
                            value={btn.example || ""}
                            onChange={(e) => updateButton(idx, "example", e.target.value)}
                            className="px-2.5 py-1.5 border border-gray-300 rounded-lg text-xs bg-white"
                          />
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                {/* ── MESSAGE VALIDITY PERIOD (Utility / Auth) ── */}
                {["UTILITY", "AUTHENTICATION"].includes(category) && (
                  <div className="p-3.5 bg-gray-50 border border-gray-200 rounded-xl space-y-2">
                    <div className="flex items-center justify-between">
                      <div>
                        <p className="text-xs font-bold text-gray-800">Message validity period</p>
                        <p className="text-[11px] text-gray-500">Custom expiration time for delivery</p>
                      </div>
                      <input
                        type="checkbox"
                        checked={Boolean(newTemplate.validity_period_minutes)}
                        onChange={(e) =>
                          setNewTemplate({
                            ...newTemplate,
                            validity_period_minutes: e.target.checked ? 10 : null
                          })
                        }
                        className="rounded text-emerald-600 focus:ring-emerald-500 w-4 h-4"
                      />
                    </div>
                    {Boolean(newTemplate.validity_period_minutes) && (
                      <div className="flex items-center gap-2 pt-2">
                        <span className="text-xs text-gray-600">Validity:</span>
                        <select
                          value={newTemplate.validity_period_minutes || 10}
                          onChange={(e) =>
                            setNewTemplate({ ...newTemplate, validity_period_minutes: parseInt(e.target.value) })
                          }
                          className="px-2.5 py-1 bg-white border border-gray-300 rounded-md text-xs font-bold"
                        >
                          <option value={10}>10 minutes (Standard)</option>
                          <option value={30}>30 minutes</option>
                          <option value={60}>1 hour</option>
                          <option value={1440}>24 hours</option>
                        </select>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* ═══════════════════════ STEP 3: REVIEW & VARIABLE MAPPING ═══════════════════════ */}
            {step === 3 && (
              <div className="space-y-6 animate-in fade-in">
                <div>
                  <h3 className="text-base font-bold text-gray-900">Review Samples & Variable Mappings</h3>
                  <p className="text-xs text-gray-500 mt-0.5">
                    Meta requires sample values for every placeholder to test approval. You can also bind variables to your CRM fields.
                  </p>
                </div>

                {/* Inline Validation Warnings */}
                {validationErrors.length > 0 && (
                  <div className="p-4 bg-red-50 border border-red-200 rounded-xl space-y-1.5">
                    <div className="flex items-center gap-2 text-red-800 font-bold text-xs">
                      <Info className="w-4 h-4 text-red-600 shrink-0" />
                      Meta Template Rejection Warnings:
                    </div>
                    <ul className="list-disc list-inside space-y-1 text-xs text-red-700 pl-1">
                      {validationErrors.map((err, i) => (
                        <li key={i}>{err}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {bodyVariables.length === 0 ? (
                  <div className="p-6 bg-gray-50 rounded-xl border border-gray-200 text-center text-gray-500 text-xs">
                    This template contains no variable placeholders ({`{{1}}`}). It is ready for direct submission!
                  </div>
                ) : (
                  <div className="space-y-3">
                    {bodyVariables.map((param, idx) => {
                      const sampleVal = (newTemplate.sample_values?.body || [])[idx] || "";
                      const cm = (newTemplate.variable_mappings || {})[param] || {};
                      const cv = cm.type ? `${cm.type}|${cm.value || ""}` : "";

                      return (
                        <div key={param} className="p-3.5 bg-gray-50 rounded-xl border border-gray-200 space-y-2.5">
                          <div className="flex items-center justify-between">
                            <span className="font-mono font-bold text-emerald-800 bg-emerald-100 px-2.5 py-1 rounded-md text-xs">
                              {`{{${param}}}`}
                            </span>
                            <span className="text-[10px] text-gray-400 uppercase font-semibold">Meta Sample & CRM Map</span>
                          </div>

                          {/* Meta review sample value */}
                          <div>
                            <label className="block text-[11px] font-bold text-gray-700 mb-1">
                              Meta Sample Text (Mandatory for Review)
                            </label>
                            <input
                              type="text"
                              placeholder={`Sample value for {{${param}}} (e.g. Ramesh)`}
                              value={sampleVal}
                              onChange={(e) => {
                                const newSamples = [...(newTemplate.sample_values?.body || [])];
                                newSamples[idx] = e.target.value;
                                setNewTemplate((prev) => ({
                                  ...prev,
                                  sample_values: { ...(prev.sample_values || {}), body: newSamples }
                                }));
                              }}
                              className="w-full px-3 py-1.5 border border-gray-300 rounded-lg text-xs bg-white focus:ring-2 focus:ring-[#25D366]"
                            />
                          </div>

                          {/* Platform CRM Auto-Mapping */}
                          <div>
                            <label className="block text-[11px] font-bold text-blue-700 mb-1">
                              Auto-Map to JWL CRM Field
                            </label>
                            <select
                              value={cv}
                              onChange={(e) => {
                                const [type, ...rest] = e.target.value.split("|");
                                const valPart = rest.join("|");
                                setNewTemplate((prev) => ({
                                  ...prev,
                                  variable_mappings: {
                                    ...(prev.variable_mappings || {}),
                                    [param]: { type, value: valPart }
                                  }
                                }));
                              }}
                              className="w-full px-3 py-1.5 border border-blue-200 rounded-lg text-xs bg-white text-gray-800 focus:ring-2 focus:ring-blue-400"
                            >
                              <option value="">— choose CRM contact field —</option>
                              {TEMPLATE_FIELD_OPTIONS.map((g) => (
                                <optgroup key={g.group} label={g.group}>
                                  {g.options.map((opt) => (
                                    <option key={opt.value} value={opt.value}>
                                      {opt.label}
                                    </option>
                                  ))}
                                </optgroup>
                              ))}
                            </select>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* RIGHT COLUMN: Realistic Live WhatsApp Device Preview (Col 5) */}
          <div className="lg:col-span-5 bg-[#E5DDD5] p-6 flex flex-col justify-between items-center relative overflow-hidden border-t lg:border-t-0">
            <div className="w-full max-w-sm">
              <div className="flex items-center justify-between mb-3 text-xs text-gray-600 font-bold uppercase tracking-wider">
                <span>WhatsApp Device Preview</span>
                <span className="flex items-center gap-1 text-[11px] text-emerald-700 font-normal">
                  <span className="w-2 h-2 rounded-full bg-[#25D366] inline-block animate-pulse"></span> Live
                </span>
              </div>

              {/* Chat Bubble Container */}
              <div className="bg-white rounded-2xl shadow-lg border border-black/5 overflow-hidden text-gray-900 transition-all">
                
                {/* Header preview (Media or Text) */}
                {newTemplate.header_type === "TEXT" && newTemplate.header_text && (
                  <div className="px-4 pt-3.5 pb-1 font-bold text-sm text-gray-900 border-b border-gray-100">
                    {newTemplate.header_text}
                  </div>
                )}

                {newTemplate.header_type === "IMAGE" && (
                  getPreviewMediaUrl() ? (
                    <div className="w-full max-h-48 bg-black/5 overflow-hidden border-b border-gray-100 flex items-center justify-center">
                      <img
                        src={getPreviewMediaUrl()}
                        alt="Header preview"
                        className="w-full h-auto max-h-48 object-cover"
                        onError={(e) => {
                          const parent = e.target.parentElement;
                          e.target.style.display = "none";
                          if (parent) {
                            const fallback = document.createElement("div");
                            fallback.className = "w-full h-36 bg-gray-200 flex flex-col items-center justify-center text-gray-500 gap-1";
                            const label = document.createElement("span");
                            label.className = "text-[11px] font-semibold";
                            label.textContent = "[IMAGE Media Header]";
                            fallback.appendChild(label);
                            parent.replaceChildren(fallback);
                          }
                        }}
                      />
                    </div>
                  ) : (
                    <div className="w-full h-36 bg-gray-200 flex flex-col items-center justify-center text-gray-500 gap-1 border-b border-gray-100">
                      <ImageIcon className="w-8 h-8 text-gray-400" />
                      <span className="text-[11px] font-semibold">[IMAGE Media Header]</span>
                    </div>
                  )
                )}

                {newTemplate.header_type === "VIDEO" && (
                  getPreviewMediaUrl() ? (
                    <div className="w-full bg-black border-b border-gray-100 overflow-hidden flex items-center justify-center">
                      <video
                        src={getPreviewMediaUrl()}
                        controls
                        playsInline
                        preload="metadata"
                        className="w-full max-h-52 object-contain bg-black"
                      />
                    </div>
                  ) : (
                    <div className="w-full h-36 bg-gray-200 flex flex-col items-center justify-center text-gray-500 gap-1 border-b border-gray-100">
                      <Video className="w-8 h-8 text-gray-400" />
                      <span className="text-[11px] font-semibold">[VIDEO Media Header]</span>
                    </div>
                  )
                )}

                {newTemplate.header_type === "DOCUMENT" && (
                  <div className="p-3 bg-gray-50 flex items-center gap-2.5 border-b border-gray-200">
                    <FileSpreadsheet className="w-6 h-6 text-red-500" />
                    <div>
                      <p className="text-xs font-bold text-gray-800">Attachment.pdf</p>
                      <p className="text-[10px] text-gray-400">PDF Document • 1.2 MB</p>
                    </div>
                  </div>
                )}

                {subType === "ORDER_STATUS" && (
                  <div className="p-2.5 bg-gray-100 border-b border-gray-200 text-xs font-mono font-bold text-gray-700">
                    Status: {"{{Order Status}}"}
                  </div>
                )}

                {/* Carousel Cards Live Swiper Preview */}
                {subType === "CAROUSEL" && (
                  <div className="p-3 bg-gray-50 border-b border-gray-200">
                    <div className="flex items-center gap-1 text-[11px] font-bold text-gray-600 mb-2">
                      <Layers className="w-3.5 h-3.5 text-emerald-600" />
                      Scrollable Cards ({(newTemplate.carousel_cards || []).length}):
                    </div>
                    <div className="flex gap-2.5 overflow-x-auto pb-2 scrollbar-thin">
                      {(newTemplate.carousel_cards || []).map((c, i) => {
                        // Merge card's URL button with any global bottom button(s) added
                        const displayBtns = [...(c.buttons || [])];
                        if ((newTemplate.buttons || []).length > 0) {
                          newTemplate.buttons.forEach((gBtn) => {
                            if (!displayBtns.some((b) => b.type === gBtn.type && b.text === gBtn.text)) {
                              displayBtns.push(gBtn);
                            }
                          });
                        }

                        return (
                          <div
                            key={i}
                            className="min-w-[185px] max-w-[185px] bg-white rounded-xl shadow-xs border border-gray-200 overflow-hidden shrink-0 flex flex-col justify-between"
                          >
                            <div>
                              {(c.header_url || c.header_handle) ? (
                                <img
                                  src={
                                    (c.header_url && c.header_url.startsWith("/uploads/"))
                                      ? (import.meta.env.VITE_API_URL || "") + c.header_url
                                      : (c.header_url || c.header_handle)
                                  }
                                  alt={"Card " + (i + 1)}
                                  className="w-full aspect-[1.91/1] object-cover bg-black/5"
                                />
                              ) : (
                                <div className="w-full aspect-[1.91/1] bg-gray-100 flex items-center justify-center text-[10px] text-gray-400">
                                  [Card Image (1.91:1)]
                                </div>
                              )}
                              <div className="p-2 text-[11px] text-gray-800 leading-snug">
                                {c.body_text ? renderFormattedWhatsAppText(c.body_text) : "Card description..."}
                              </div>
                            </div>
                            {displayBtns.length > 0 && (
                              <div className="border-t border-gray-100 divide-y divide-gray-100 bg-[#FAFAFA]">
                                {displayBtns.slice(0, 2).map((b, bI) => (
                                  <div
                                    key={bI}
                                    className="py-1.5 px-2 text-center text-[11px] font-bold text-[#00A884] flex items-center justify-center gap-1"
                                  >
                                    {b.type === "URL" && <ExternalLink className="w-3 h-3 text-[#00A884]" />}
                                    {b.type === "QUICK_REPLY" && <span className="text-[11px]">↩</span>}
                                    {b.type === "PHONE_NUMBER" && <Phone className="w-3 h-3 text-[#00A884]" />}
                                    {b.type === "COPY_CODE" && <Copy className="w-3 h-3 text-[#00A884]" />}
                                    <span>{b.text || (b.type === "QUICK_REPLY" ? "Request a Callback" : "Shop Now")}</span>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Message Body */}
                <div className="p-4 text-xs leading-relaxed text-gray-800 break-words">
                  {renderFormattedWhatsAppText(getRenderedPreviewBody())}
                  <div className="flex justify-end items-center gap-1 mt-2 text-[10px] text-gray-400">
                    <span>11:59 AM</span>
                    <span className="text-[#53bdeb]">✓✓</span>
                  </div>
                </div>

                {/* Message Footer */}
                {subType !== "CAROUSEL" && newTemplate.footer_text && (
                  <div className="px-4 pb-2 text-[10px] text-gray-400 border-t border-gray-50">
                    {newTemplate.footer_text}
                  </div>
                )}

                {/* Action Buttons Mockup (Standard templates only; Carousel templates show buttons inside cards) */}
                {subType !== "CAROUSEL" && (newTemplate.buttons || []).length > 0 && (
                  <div className="border-t border-gray-100 divide-y divide-gray-100 bg-[#FAFAFA]">
                    {newTemplate.buttons.map((btn, i) => (
                      <div
                        key={i}
                        className="py-2.5 px-3 text-center text-xs font-bold text-[#00A884] flex items-center justify-center gap-1.5 hover:bg-gray-100 cursor-default"
                      >
                        {btn.type === "URL" && <ExternalLink className="w-3.5 h-3.5" />}
                        {btn.type === "PHONE_NUMBER" && <Phone className="w-3.5 h-3.5" />}
                        {btn.type === "COPY_CODE" && <Copy className="w-3.5 h-3.5" />}
                        {btn.text || "Action"}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="text-[11px] text-gray-500 text-center mt-4">
              JWL WhatsApp Business Verified Account
            </div>
          </div>
        </div>

        {/* Modal Bottom Footer / Navigation */}
        <div className="px-6 py-3.5 bg-white border-t border-gray-200 flex items-center justify-between">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 border border-gray-300 rounded-lg text-xs font-semibold text-gray-700 hover:bg-gray-50 transition"
          >
            Cancel
          </button>

          <div className="flex items-center gap-2">
            {step > 1 && (
              <button
                type="button"
                onClick={() => setStep(step - 1)}
                className="flex items-center gap-1 px-4 py-2 border border-gray-300 rounded-lg text-xs font-bold text-gray-700 hover:bg-gray-50 transition"
              >
                <ChevronLeft className="w-4 h-4" />
                Previous
              </button>
            )}

            {step < 3 ? (
              <button
                type="button"
                onClick={() => {
                  if (step === 1 && !newTemplate.template_name) {
                    setNewTemplate((prev) => ({ ...prev, template_name: "custom_template_" + Date.now().toString().slice(-4) }));
                  }
                  setStep(step + 1);
                }}
                className="flex items-center gap-1.5 bg-[#25D366] hover:bg-[#1EBE5D] text-white px-5 py-2 rounded-lg text-xs font-bold shadow-md transition"
              >
                Next
                <ChevronRight className="w-4 h-4" />
              </button>
            ) : (
              <button
                type="button"
                onClick={(e) => {
                  {/* Validate Carousel Cards before submission */}
                  if (subType === "CAROUSEL") {
                    const cards = newTemplate.carousel_cards || [];
                    if (cards.length < 2) {
                      alert("Meta requires a minimum of 2 carousel cards.");
                      return;
                    }
                    const emptyCardIdx = cards.findIndex(c => !c.header_url && !c.header_handle);
                    if (emptyCardIdx !== -1) {
                      alert(`Card #${emptyCardIdx + 1} has no image uploaded or attached.\n\nMeta requires every carousel card to have an image header before submission.`);
                      return;
                    }

                    newTemplate.header_type = "NONE";
                    newTemplate.header_text = "";
                    newTemplate.footer_text = "";

                    // If user added bottom button(s), automatically merge into every card
                    const globalBtns = newTemplate.buttons || [];
                    if (globalBtns.length > 0 && Array.isArray(newTemplate.carousel_cards)) {
                      newTemplate.carousel_cards = newTemplate.carousel_cards.map((card) => {
                        const existingBtns = [...(card.buttons || [])];
                        // Button 1 is the card's URL button (Shop Now)
                        const cardUrlBtn = existingBtns.find((b) => b.type === "URL") || existingBtns[0] || {
                          type: "URL",
                          text: "Shop Now",
                          url: "https://jwlbillion.com/"
                        };
                        const cardMerged = [cardUrlBtn];
                        // Button 2 is the shared bottom button (e.g. Request a Callback)
                        globalBtns.forEach((gBtn) => {
                          if (cardMerged.length < 2 && !cardMerged.some((b) => b.type === gBtn.type && b.text === gBtn.text)) {
                            cardMerged.push(gBtn);
                          }
                        });
                        return {
                          ...card,
                          buttons: cardMerged
                        };
                      });
                    }
                  }
                  // Frontend auto-clean: convert **bold** -> *bold* and fix punctuation inside asterisks (*word:* -> *word*:)
                  const sanitizeForWhatsApp = (textVal) => {
                    if (!textVal) return textVal;
                    return textVal
                      .replace(/\*\*([^\*\n]+?)\*\*/g, "*$1*")
                      .replace(/\*([^\*\n]+?)([:!?,.]+)\*/g, "*$1*$2")
                      .replace(/\*([:!?,.]+)([^\*\n]+?)\*/g, "$1*$2*");
                  };

                  if (newTemplate.body_text) {
                    newTemplate.body_text = sanitizeForWhatsApp(newTemplate.body_text);
                  }
                  if (newTemplate.header_text) {
                    newTemplate.header_text = sanitizeForWhatsApp(newTemplate.header_text);
                  }
                  if (Array.isArray(newTemplate.carousel_cards)) {
                    newTemplate.carousel_cards = newTemplate.carousel_cards.map(c => ({
                      ...c,
                      body_text: sanitizeForWhatsApp(c.body_text)
                    }));
                  }

                  onSubmit(e);
                }}
                className="flex items-center gap-2 bg-[#25D366] hover:bg-[#1EBE5D] text-white px-6 py-2 rounded-lg text-xs font-bold shadow-md transition"
              >
                <CheckCircle2 className="w-4 h-4" />
                Submit to Meta & Save
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Image Crop & Reposition Modal */}
      <ImageCropModal
        isOpen={cropModalState.isOpen}
        imageSrc={cropModalState.imageSrc}
        title={cropModalState.isStandardHeader ? "Crop Header Image" : `Crop & Position Card #${(cropModalState.cardIdx ?? 0) + 1} Image`}
        aspect={cropModalState.isStandardHeader ? 16 / 9 : 1.91}
        initialPreset={cropModalState.initialPreset || "1125x600"}
        onClose={() =>
          setCropModalState({
            isOpen: false,
            imageSrc: null,
            cardIdx: null,
            isStandardHeader: false,
            initialPreset: "1125x600"
          })
        }
        onCropComplete={async (croppedBlob) => {
          await uploadCroppedBlob(croppedBlob, cropModalState.cardIdx, cropModalState.isStandardHeader);
        }}
      />
    </div>
  );
}
