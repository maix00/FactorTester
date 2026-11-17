import Foundation

enum TestJobResultArtifactResolver {
    static func image(
        for declaration: TestJobOutputDeclaration,
        in artifacts: [TestJobArtifact]
    ) -> TestJobArtifact? {
        guard declaration.presentation == "chart",
              !["price_chart", "kline_volume", "order_flow"].contains(
                declaration.viewer
              ) else { return nil }
        return candidates(for: declaration, in: artifacts)
            .filter { $0.contentType.hasPrefix("image/") }
            .sorted { imagePriority($0) < imagePriority($1) }
            .first
    }

    static func table(
        for declaration: TestJobOutputDeclaration,
        in artifacts: [TestJobArtifact]
    ) -> TestJobArtifact? {
        guard declaration.presentation == "table"
                || declaration.viewer == "data_table" else { return nil }
        let dataArtifactName = "\(declaration.name)_data"
        return candidates(for: declaration, in: artifacts).first {
            $0.name == dataArtifactName
                && $0.contentType.hasPrefix("application/json")
        }
    }

    private static func candidates(
        for declaration: TestJobOutputDeclaration,
        in artifacts: [TestJobArtifact]
    ) -> [TestJobArtifact] {
        let declaredNames = Set(declaration.artifacts)
        let fallbackNames: Set<String> = [
            "\(declaration.name)_report", "\(declaration.name)_data",
        ]
        let names = declaredNames.isEmpty ? fallbackNames : declaredNames
        return artifacts.filter {
            ["active", "local"].contains($0.state) && names.contains($0.name)
        }
    }

    private static func imagePriority(_ artifact: TestJobArtifact) -> Int {
        artifact.contentType == "image/svg+xml" ? 0 : 1
    }
}
