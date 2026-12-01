"""PlantUML parser for Phase 1: Symbolic Brain."""

import re
from typing import Dict, List, Optional, Tuple

from archguard.common.exceptions import ParsingError
from archguard.common.logger import get_logger

logger = get_logger(__name__)


class PlantUMLParser:
    """Parser for PlantUML architecture specification files.

    This class reads PlantUML files and extracts architectural information
    including layers, classes, and the relationships between classes:
    dependency (-->, ..>), inheritance (<|--, --|>), realization (<|.., ..|>),
    composition (*--, --*), and aggregation (o--, --o).

    Layers and classes are extracted in a single forward pass over the file,
    tracking package nesting with a stack as it goes - a class's layer is
    whatever package is on top of the stack when the class is encountered.
    This replaces scanning backward from each class's position to find its
    enclosing package, which cost O(file size) per class.
    """

    PACKAGE_PATTERN = re.compile(r'package\s+"([^"]+)"\s*\{', re.IGNORECASE)
    CLASS_PATTERN = re.compile(r'\bclass\s+(\w+)', re.IGNORECASE)
    DESCRIPTION_PATTERN = re.compile(r":\s*(.+?)\s*$")

    # (arrow pattern, relation type, source-group index, target-group index).
    # Source/target are normalized to a consistent meaning per relation,
    # regardless of which literal direction the arrow was written in:
    #   dependency:    source calls/depends on target
    #   inheritance:   source (subclass) extends target (superclass)
    #   realization:   source (implementor) implements target (interface)
    #   composition:   source (owner) has target (part), strong ownership
    #   aggregation:   source (owner) has target (part), weak ownership
    # Checked in this order so more specific multi-character tokens (e.g.
    # "<|--") are never mistaken for a shorter one - in practice each token
    # is unambiguous on its own, but specific-first is the safer default.
    EDGE_PATTERNS: Tuple[Tuple["re.Pattern[str]", str, int, int], ...] = (
        (re.compile(r"(\w+)\s*<\|--\s*(\w+)"), "inheritance", 2, 1),
        (re.compile(r"(\w+)\s*--\|>\s*(\w+)"), "inheritance", 1, 2),
        (re.compile(r"(\w+)\s*<\|\.\.\s*(\w+)"), "realization", 2, 1),
        (re.compile(r"(\w+)\s*\.\.\|>\s*(\w+)"), "realization", 1, 2),
        (re.compile(r"(\w+)\s*\*--\s*(\w+)"), "composition", 1, 2),
        (re.compile(r"(\w+)\s*--\*\s*(\w+)"), "composition", 2, 1),
        (re.compile(r"(\w+)\s*o--\s*(\w+)"), "aggregation", 1, 2),
        (re.compile(r"(\w+)\s*--o\s*(\w+)"), "aggregation", 2, 1),
        (re.compile(r"(\w+)\s*\.\.>\s*(\w+)"), "dependency", 1, 2),
        (re.compile(r"(\w+)\s*-->\s*(\w+)"), "dependency", 1, 2),
    )

    def __init__(self):
        """Initialize the PlantUML parser."""
        self.content: Optional[str] = None
        self.lines: List[str] = []

    def parse(self, filepath: str) -> Dict:
        """Parse a PlantUML file.

        Args:
            filepath: Path to PlantUML file

        Returns:
            Dictionary containing parsed architecture data:
            {
                'layers': {...},
                'classes': {...},
                'edges': [...]
            }

        Raises:
            FileNotFoundError: If file not found
            ParsingError: If parsing fails
        """
        logger.info(f"Parsing PlantUML file: {filepath}")
        try:
            with open(filepath, "r") as f:
                self.content = f.read()
            self.lines = self.content.split("\n")
            return self._extract_architecture()
        except FileNotFoundError as e:
            raise FileNotFoundError(f"PlantUML file not found: {filepath}") from e
        except Exception as e:
            raise ParsingError(f"Failed to parse PlantUML file: {str(e)}", filepath) from e

    def _extract_architecture(self) -> Dict:
        """Extract architecture information in a single forward pass.

        Returns:
            Dictionary with extracted architecture data:
            {
                'layers': {'LayerName': {'description': str, 'classes': [list]}},
                'classes': {'ClassName': {'layer': str, 'description': str}},
                'edges': [{'source': str, 'target': str, 'edge_type': str, 'description': str}]
            }
        """
        logger.debug("Extracting architecture from PlantUML content")

        if not self.content:
            return {"layers": {}, "classes": {}, "edges": []}

        layers: Dict[str, Dict] = {}
        classes: Dict[str, Dict] = {}
        edges: List[Dict] = []
        # A stack of package names currently "open"; None marks a brace that
        # isn't a package (a class body, note block, etc.) so closing it
        # doesn't accidentally pop an enclosing package too early.
        package_stack: List[Optional[str]] = []

        for raw_line in self.lines:
            line = self._strip_comment(raw_line)
            if not line.strip():
                continue

            package_match = self.PACKAGE_PATTERN.search(line)
            if package_match:
                layer_name = package_match.group(1)
                layers.setdefault(layer_name, {"description": layer_name, "classes": []})
                package_stack.append(layer_name)
                logger.debug(f"Entered layer: {layer_name}")

            for class_match in self.CLASS_PATTERN.finditer(line):
                class_name = class_match.group(1)
                if class_name in classes:
                    continue
                layer = self._current_layer(package_stack)
                classes[class_name] = {"layer": layer, "description": class_name}
                if layer:
                    layers[layer]["classes"].append(class_name)
                logger.debug(f"Extracted class: {class_name} in layer: {layer}")

            edge = self._match_edge(line)
            if edge:
                edges.append(edge)
                logger.debug(f"Extracted edge: {edge['source']} [{edge['edge_type']}] {edge['target']}")

            # Account for this line's braces: the package pattern already
            # consumed one "{" if it matched, so only push extra (anonymous)
            # opens beyond that.
            extra_opens = line.count("{") - (1 if package_match else 0)
            for _ in range(max(extra_opens, 0)):
                package_stack.append(None)
            for _ in range(line.count("}")):
                if package_stack:
                    package_stack.pop()

        return {
            "layers": layers,
            "classes": classes,
            "edges": edges,
        }

    @staticmethod
    def _current_layer(package_stack: List[Optional[str]]) -> Optional[str]:
        """The nearest enclosing package, skipping any anonymous (non-package)
        braces on top of the stack - e.g. a class body opened on the same
        line shouldn't hide the package that class actually belongs to."""
        for entry in reversed(package_stack):
            if entry is not None:
                return entry
        return None

    @staticmethod
    def _strip_comment(line: str) -> str:
        """Blank out full-line PlantUML comments (lines starting with `'`).

        Inline trailing comments aren't handled - full-line comments are the
        dominant convention and this keeps the rule unambiguous.
        """
        if line.lstrip().startswith("'"):
            return ""
        return line

    def _match_edge(self, line: str) -> Optional[Dict]:
        """Try each relation pattern against a line, in order.

        Returns:
            An edge dict for the first matching relation, or None
        """
        for pattern, relation_type, source_idx, target_idx in self.EDGE_PATTERNS:
            match = pattern.search(line)
            if not match:
                continue

            groups = match.groups()
            source = groups[source_idx - 1]
            target = groups[target_idx - 1]

            description = ""
            desc_match = self.DESCRIPTION_PATTERN.search(line[match.end():])
            if desc_match:
                description = desc_match.group(1).strip()

            return {
                "source": source,
                "target": target,
                "edge_type": relation_type,
                "description": description,
            }

        return None
