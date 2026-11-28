import Foundation
import PDFKit

guard let paths = try? JSONDecoder().decode([String].self, from: FileHandle.standardInput.readDataToEndOfFile()) else {exit(1)}
var bodies: [String] = []
for path in paths {
    guard let doc = PDFDocument(url: URL(fileURLWithPath: path)), let body = doc.string else {exit(1)}
    bodies.append(body)
}
guard let json = try? JSONEncoder().encode(bodies) else {exit(1)}
FileHandle.standardOutput.write(json)
