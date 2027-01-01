# frozen_string_literal: true

# Tell how each test ended, and which file it is in while it runs.
require 'json'
require 'minitest'

module ZavorraReport
  PLACE = ARGV[(ARGV.index('--') || -1) + 1]

  def run
    @zv_file = File.expand_path(method(name).source_location&.first || '')
    Thread.main[:zv_test] = @zv_file
    result = super
    status = result.skipped? ? 'skipped' : result.passed? ? 'passed' : 'failed'
    line = JSON.generate([@zv_file, "#{self.class}##{name}", status, result.time || 0])
    File.open(PLACE, 'a') { |file| file.puts(line) }
    result
  ensure
    Thread.main[:zv_test] = nil
  end
end
Minitest::Test.prepend(ZavorraReport)
