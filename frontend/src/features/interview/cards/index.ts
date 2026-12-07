/**
 * Registers the interactive cards (session 07). CardHost loads this file with an eager import.meta.glob,
 * so nothing else has to import it. Unknown card types keep the GenericCard fallback.
 */
import { registerCard } from "../cardRegistry";
import { AudienceScaleCard } from "./AudienceScaleCard";
import { AutonomyPickerCard } from "./AutonomyPickerCard";
import { ChoiceCard } from "./ChoiceCard";
import { ConfirmCard } from "./ConfirmCard";
import { DataCheckerCard } from "./DataCheckerCard";
import { PatternPickerCard } from "./PatternPickerCard";
import { RoiCalculatorCard } from "./RoiCalculatorCard";
import { SystemPickerCard } from "./SystemPickerCard";

registerCard("choice", ChoiceCard);
registerCard("pattern_picker", PatternPickerCard);
registerCard("roi_calculator", RoiCalculatorCard);
registerCard("data_checker", DataCheckerCard);
registerCard("system_picker", SystemPickerCard);
registerCard("audience_scale", AudienceScaleCard);
registerCard("autonomy_picker", AutonomyPickerCard);
registerCard("confirm", ConfirmCard);
